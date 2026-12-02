"""Agent D — Advertising Compliance.

1. Deterministic rule pack (policy_pack.py) + claim registry checks. These decide.
2. Optional Claude second opinion. It can only ADD findings, never clear a deterministic block.

Fails closed: if the policy pack is older than MAX_PACK_AGE_DAYS, nothing passes.
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime, timezone

from . import policy_pack as pp
from .llm import LLM, LLMError
from .models import (CampaignBrief, CampaignStrategy, ClientProfile, ComplianceFinding, ComplianceReport,
                     CreativeVariant, Provenance)


REVIEW_SCHEMA = {
    "type": "object",
    "properties": {
        "findings": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "variant_id": {"type": "string"},
                    "rule_id": {"type": "string"},
                    "severity": {"type": "string", "enum": ["BLOCK", "REVIEW"]},
                    "excerpt": {"type": "string"},
                    "message": {"type": "string"},
                },
                "required": ["variant_id", "rule_id", "severity", "excerpt", "message"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["findings"],
    "additionalProperties": False,
}

REVIEW_SYSTEM = """You are a strict reviewer of Meta ads for Indian small businesses.
Check each variant against Meta's Advertising Standards (deceptive or misleading claims, personal attributes,
health and wellness, drugs and pharmaceuticals, financial products, third-party IP, discriminatory practices)
and Indian consumer-protection norms on misleading ads. Also check that every factual statement is supported
by the confirmed facts provided. Report only real problems; quote the exact excerpt. Use BLOCK for clear
violations or unsupported facts, REVIEW for judgment calls. Return an empty list if there are none."""


class ComplianceAgent:
    def __init__(self, llm: LLM | None = None, today: date | None = None,
                 max_pack_age_days: int = pp.MAX_PACK_AGE_DAYS):
        self.llm = llm
        self.today = today or date.today()
        self.max_pack_age_days = max_pack_age_days
        self._rules = [(r, r.compiled()) for r in pp.RULES]
        self._fin = [re.compile(p, re.IGNORECASE) for p in pp.FINANCIAL_PATTERNS]
        self._sensitive = [re.compile(p, re.IGNORECASE) for p in pp.SENSITIVE_TARGETING_PATTERNS]

    # ------------------------------------------------------------------ public
    def review(self, profile: ClientProfile, brief: CampaignBrief, strategy: CampaignStrategy,
               variants: list[CreativeVariant]) -> ComplianceReport:
        findings: list[ComplianceFinding] = []
        special: set[str] = set()
        cat = pp.CATEGORY_KEYS.get(profile.category, {})

        pack_age = (self.today - date.fromisoformat(pp.PACK_LAST_VERIFIED)).days
        if pack_age > self.max_pack_age_days:
            findings.append(ComplianceFinding("*", "POLICY_PACK_STALE", "BLOCK", pp.PACK_VERSION,
                                              f"Policy pack last verified {pack_age} days ago; re-verify Meta "
                                              "Advertising Standards before any campaign passes.", pp.ADS))
        if cat.get("regulated"):
            findings.append(ComplianceFinding("*", "REGULATED_CATEGORY", "REVIEW", profile.category,
                                              pp.REGULATED_REVIEW_NOTES.get(profile.category, "Regulated category."),
                                              pp.ADS))
        for a in strategy.ad_sets:
            if a.age_min < 18:
                findings.append(ComplianceFinding("*", "AGE_FLOOR", "BLOCK", str(a.age_min),
                                                  "Ad sets must target 18+.", pp.ADS))
            for rx in self._sensitive:
                m = rx.search(a.audience_description)
                if m:
                    findings.append(ComplianceFinding("*", "SENSITIVE_TARGETING", "BLOCK", m.group(0),
                                                      f"Audience for {a.key} references a sensitive attribute.",
                                                      pp.URL_DISCRIMINATION))

        for v in variants:
            vf, sac = self._check_variant(profile, brief, v, cat)
            findings.extend(vf)
            special |= sac

        if special:
            findings.append(ComplianceFinding("*", "SPECIAL_AD_CATEGORY", "REVIEW", ",".join(sorted(special)),
                                              "Financial products/services language found: the campaign must be "
                                              "declared as a Special Ad Category, which restricts targeting.",
                                              pp.URL_SAC))

        if self.llm is not None:
            findings.extend(self._claude_review(profile, variants))

        plan_block = any(f.variant_id == "*" and f.severity == "BLOCK" for f in findings)
        blocked = {f.variant_id for f in findings if f.severity == "BLOCK" and f.variant_id != "*"}
        approved = [] if plan_block else [v.id for v in variants if v.id not in blocked]
        return ComplianceReport(
            passed=bool(approved) and not plan_block,
            findings=findings,
            approved_variant_ids=approved,
            blocked_variant_ids=sorted({v.id for v in variants} - set(approved)),
            special_ad_categories=sorted(special),
            needs_human_review=bool(cat.get("regulated")) or any(
                f.severity == "REVIEW" and (f.variant_id == "*" or f.variant_id in approved) for f in findings),
            policy_pack_version=pp.PACK_VERSION,
            reviewed_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        )

    # ------------------------------------------------------------------ per-variant rules
    def _check_variant(self, profile: ClientProfile, brief: CampaignBrief, v: CreativeVariant, cat: dict):
        out: list[ComplianceFinding] = []
        special: set[str] = set()
        text = "\n".join([v.primary_text, v.headline, v.description])

        claims_by_id = {c.id: c for c in profile.claims}
        offers_by_id = {o.id: o for o in profile.offers}
        # Only OWNER_CONFIRMED claims/offers support anything an ad says.
        ref_claims = [claims_by_id[c] for c in v.claim_ids
                      if c in claims_by_id and claims_by_id[c].provenance == Provenance.OWNER_CONFIRMED]
        ref_offers = [offers_by_id[c] for c in v.claim_ids
                      if c in offers_by_id and offers_by_id[c].provenance == Provenance.OWNER_CONFIRMED]
        supported_text = " ".join([c.text for c in ref_claims] + [o.text for o in ref_offers]).lower()

        def add(rule_id, sev, excerpt, msg, url=pp.URL_PROHIBITED_PRACTICES):
            out.append(ComplianceFinding(v.id, rule_id, sev, excerpt, msg, url))

        for cid in v.claim_ids:
            if cid not in claims_by_id and cid not in offers_by_id:
                add("UNKNOWN_CLAIM", "BLOCK", cid, f"Claim/offer '{cid}' is not in the owner-confirmed registry.")
                continue
            item = claims_by_id.get(cid) or offers_by_id.get(cid)
            if item.provenance != Provenance.OWNER_CONFIRMED:
                add("UNAPPROVED_CLAIM", "BLOCK", item.text[:60],
                    f"'{cid}' is {item.provenance}: the owner has not approved it for advertising.")

        # Known-but-unapproved claims/offers written into the copy without being referenced.
        for item in list(profile.claims) + list(profile.offers):
            if item.provenance == Provenance.OWNER_CONFIRMED:
                continue
            for pat in item.patterns:
                m = re.search(pat, text, re.IGNORECASE)
                if m:
                    add("UNAPPROVED_CLAIM", "BLOCK", m.group(0),
                        f"Copy states '{item.id}' ({item.provenance}), which the owner has not approved.")
                    break

        for name in profile.restricted_names:
            if name and re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", text, re.IGNORECASE):
                add("THIRD_PARTY_NAME", "BLOCK", name,
                    "Third-party tool names must not appear in ads or be presented as partners.", pp.URL_IP)

        # Policy rules
        for rule, patterns in self._rules:
            if rule.categories is not None and profile.category not in rule.categories:
                continue
            if rule.health_only and not cat.get("health"):
                continue
            for rx in patterns:
                for m in rx.finditer(text):
                    excerpt = m.group(0)
                    covered = any(excerpt.lower() in c.text.lower() for c in ref_claims
                                  if c.kind in rule.allow_if_claim_kinds) or (
                        rule.allow_if_confirmed_offer and any(excerpt.lower() in o.text.lower() for o in ref_offers))
                    if not covered:
                        add(rule.id, rule.severity, excerpt, rule.message, rule.policy_url)

        # Prices must match a confirmed, non-sample price (or setup fee) or a referenced confirmed offer
        def amounts(s):
            return {a for a in (s.price_minor, s.setup_fee_minor) if a is not None}
        real_prices, sample_prices, unconfirmed_prices = set(), set(), set()
        for s in profile.services:
            if s.price_is_sample:
                sample_prices |= amounts(s)
            elif s.price_provenance == Provenance.OWNER_CONFIRMED:
                real_prices |= amounts(s)
            else:
                unconfirmed_prices |= amounts(s)
        for m in pp.PRICE_PATTERN.finditer(text):
            minor = int(round(float(m.group(1).replace(",", "")) * 100))
            if minor in real_prices or m.group(0).lower() in supported_text:
                continue
            if minor in sample_prices:
                add("SAMPLE_PRICE", "BLOCK", m.group(0), "This price is marked as a sample in Business Intake.")
            elif minor in unconfirmed_prices:
                add("UNCONFIRMED_PRICE", "BLOCK", m.group(0),
                    "This price is in the intake draft but not confirmed for advertising (e.g. GST or setup terms).")
            else:
                add("UNVERIFIED_PRICE", "BLOCK", m.group(0), "Price does not match the confirmed catalogue.")

        for m in pp.PERCENT_PATTERN.finditer(text):
            if m.group(0).lower().replace(" ", "") not in supported_text.replace(" ", ""):
                add("UNVERIFIED_FIGURE", "BLOCK", m.group(0), "Percentages must come from a confirmed offer.")

        # Offers must be valid for the whole campaign
        for o in ref_offers:
            if o.valid_to and brief.end_date and o.valid_to < brief.end_date:
                add("OFFER_EXPIRES", "REVIEW", o.text, f"Offer ends {o.valid_to}, before the campaign ends.")
            if o.valid_from and brief.start_date and o.valid_from > brief.start_date:
                add("OFFER_NOT_STARTED", "REVIEW", o.text, f"Offer starts {o.valid_from}, after the campaign starts.")

        for name in profile.competitor_names:
            if name and re.search(r"\b" + re.escape(name) + r"\b", text, re.IGNORECASE):
                add("COMPETITOR_MENTION", "BLOCK", name, "Do not mention competitors.", pp.URL_IP)

        # Asset rights
        assets = {a.id: a for a in profile.assets}
        if not v.asset_ids:
            add("NO_ASSET", "BLOCK", v.visual_concept[:60],
                "No owner-confirmed image or video attached; the owner must supply one.", pp.URL_IP)
        for aid in v.asset_ids:
            a = assets.get(aid)
            if a is None:
                add("UNKNOWN_ASSET", "BLOCK", aid, "Asset is not in the client's confirmed library.", pp.URL_IP)
            elif not a.ownership_confirmed or a.source not in profile.usable_asset_sources():
                add("ASSET_RIGHTS", "BLOCK", aid,
                    f"Asset source '{a.source}' / ownership_confirmed={a.ownership_confirmed}: no right to use it.",
                    pp.URL_IP)

        for rx in self._fin:
            m = rx.search(text)
            if m:
                special.add("FINANCIAL_PRODUCTS_SERVICES")
                add("FINANCIAL_LANGUAGE", "REVIEW", m.group(0),
                    "Financial products language: Special Ad Category applies.", pp.URL_FINANCIAL)
                break

        for fld, limit in pp.COPY_LENGTH_HINTS.items():
            val = getattr(v, fld)
            if len(val) > limit:
                add("COPY_LENGTH", "INFO", val[:40] + "...", f"{fld} is {len(val)} chars; may be truncated "
                    f"beyond ~{limit} on some placements.", "")
        return out, special

    # ------------------------------------------------------------------ claude second opinion
    def _claude_review(self, profile: ClientProfile, variants: list[CreativeVariant]) -> list[ComplianceFinding]:
        facts = {
            "category": profile.category,
            "services": [{"name": s.name, "price_minor": s.price_minor if (
                not s.price_is_sample and s.price_provenance == Provenance.OWNER_CONFIRMED) else None}
                         for s in profile.services],
            "confirmed_claims": [{"id": c.id, "kind": c.kind, "text": c.text} for c in profile.usable_claims()],
            "confirmed_offers": [{"id": o.id, "text": o.text} for o in profile.usable_offers()],
            "NOT_approved_do_not_allow": [{"id": c.id, "text": c.text, "status": str(c.provenance)}
                                          for c in list(profile.claims) + list(profile.offers)
                                          if c.provenance != Provenance.OWNER_CONFIRMED],
        }
        payload = {"facts": facts, "variants": [
            {"id": v.id, "language": v.language, "primary_text": v.primary_text, "headline": v.headline,
             "description": v.description, "claim_ids": v.claim_ids} for v in variants]}
        try:
            out = self.llm.generate_json(task="compliance_review", system=REVIEW_SYSTEM, schema=REVIEW_SCHEMA,
                                         effort="high", prompt=json.dumps(payload, ensure_ascii=False, indent=1))
        except LLMError as e:
            # Fail closed: if the second opinion cannot run, everything goes to human review.
            return [ComplianceFinding("*", "CLAUDE_REVIEW_UNAVAILABLE", "REVIEW", "", str(e), "", "claude")]
        valid_ids = {v.id for v in variants} | {"*"}
        result = []
        for f in out.get("findings", []):
            if f.get("severity") not in ("BLOCK", "REVIEW") or f.get("variant_id") not in valid_ids:
                continue
            result.append(ComplianceFinding(f["variant_id"], "CLAUDE:" + f["rule_id"], f["severity"],
                                            f["excerpt"], f["message"], pp.ADS, "claude"))
        return result
