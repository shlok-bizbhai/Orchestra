"""Agent C — Creative Generation (Claude).

Input is limited to owner-confirmed material plus ownership-confirmed asset IDs. Every variant
lists the claim IDs and asset IDs it relies on, so Compliance can check them.
"""
from __future__ import annotations

import json

from .llm import LLM, SHARED_RULES
from .models import CampaignBrief, CampaignStrategy, ClientProfile, CreativeVariant, format_inr

CTA_BY_DESTINATION = {
    "WHATSAPP": ["WHATSAPP_MESSAGE"],
    "LEAD_FORM": ["SIGN_UP", "GET_QUOTE", "BOOK_NOW", "LEARN_MORE"],
    "WEBSITE": ["LEARN_MORE", "BOOK_NOW", "SHOP_NOW", "ORDER_NOW", "CONTACT_US"],
    "NONE": ["LEARN_MORE"],
}

CREATIVE_SCHEMA = {
    "type": "object",
    "properties": {
        "variants": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "language": {"type": "string"},
                    "angle": {"type": "string"},
                    "primary_text": {"type": "string"},
                    "headline": {"type": "string"},
                    "description": {"type": "string"},
                    "cta": {"type": "string"},
                    "visual_concept": {"type": "string"},
                    "asset_ids": {"type": "array", "items": {"type": "string"}},
                    "claim_ids": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["language", "angle", "primary_text", "headline", "description", "cta",
                             "visual_concept", "asset_ids", "claim_ids"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["variants"],
    "additionalProperties": False,
}

CREATIVE_SYSTEM = f"""You write Meta (Facebook + Instagram) ad copy for small local businesses in India.
Write short, specific, honest copy in the brand tone. Hooks should come from real benefits and confirmed offers.
For Hindi use Devanagari; for Hinglish use Roman script, natural and simple.
Each variant must list in claim_ids every confirmed claim/offer it relies on, and in asset_ids only the
asset IDs provided. If no asset fits, leave asset_ids empty and describe the photo the owner should take.
Use only the CTA types allowed for this destination.
{SHARED_RULES}"""


class CreativeAgent:
    def __init__(self, llm: LLM):
        self.llm = llm

    def generate(self, profile: ClientProfile, brief: CampaignBrief, strategy: CampaignStrategy,
                 variants_per_language: int = 3) -> list[CreativeVariant]:
        languages = brief.languages or profile.languages[:1] or ["English"]
        dest = str(brief.destination)
        allowed_ctas = CTA_BY_DESTINATION.get(dest, ["LEARN_MORE"])
        assets = [{"id": a.id, "kind": a.kind, "caption": a.caption} for a in profile.usable_assets()]
        material = {
            "business_name": profile.business_name,
            "business_model": profile.business_model or "B2C",
            "target_customers": profile.target_customers,
            "city": profile.city or "Not provided",
            "brand_tone": profile.brand_tone,
            f"description [{profile.provenance_of('description')}]": profile.description,
            "services": [
                {"name": s.name, "description": s.description,
                 "price": None if (s.price_minor is None or s.price_is_sample
                                   or s.price_provenance != "OWNER_CONFIRMED") else
                 f"{format_inr(s.price_minor)}{'/' + s.price_unit if s.price_unit else ''}"}
                for s in profile.services],
            "confirmed_claims": [{"id": c.id, "kind": c.kind, "text": c.text} for c in profile.usable_claims()],
            "confirmed_offers": [{"id": o.id, "text": o.text, "valid_to": o.valid_to} for o in profile.usable_offers()],
            "NOT_approved_never_state": [c.text for c in list(profile.claims) + list(profile.offers)
                                         if c.provenance != "OWNER_CONFIRMED"],
            "never_name": profile.restricted_names + profile.competitor_names,
            "featured_service": brief.featured_service,
            "featured_offer_id": brief.featured_offer_id,
            "assets": assets,
            "strategy_angles": strategy.creative_angles,
            "angle_ideas [AI_DISCOVERY_SUGGESTION - not facts]": profile.discovery_angles,
            "destination": dest,
            "allowed_ctas": allowed_ctas,
            "languages": languages,
            "variants_per_language": variants_per_language,
        }
        out = self.llm.generate_json(task="creative", system=CREATIVE_SYSTEM, schema=CREATIVE_SCHEMA,
                                     effort="medium",
                                     prompt="Material:\n" + json.dumps(material, ensure_ascii=False, indent=1))
        variants = []
        for i, v in enumerate(out.get("variants", []), start=1):
            cta = v["cta"] if v["cta"] in allowed_ctas else allowed_ctas[0]
            variants.append(CreativeVariant(
                id=f"v{i}", language=v["language"], angle=v["angle"], primary_text=v["primary_text"].strip(),
                headline=v["headline"].strip(), description=v["description"].strip(), cta=cta,
                visual_concept=v["visual_concept"],
                # Unknown asset IDs are kept so Compliance can flag them rather than silently dropping them.
                asset_ids=list(v["asset_ids"]), claim_ids=list(v["claim_ids"]),
            ))
        if not variants:
            raise ValueError("Creative agent returned no variants")
        return variants
