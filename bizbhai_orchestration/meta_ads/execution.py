"""Agent E — Campaign Execution. Deterministic code only; no LLM touches this path.

create_paused()  needs a PLAN approval (and COMPLIANCE_REVIEW when flagged) for this exact plan hash.
                 Every create is PAUSED, preceded by a validate_only dry run, and idempotent.
go_live()        needs a GO_LIVE approval for this exact deployment hash with max_spend >= lifetime budgets,
                 and no ad DISAPPROVED by Meta. Activates ads -> ad sets -> campaign (campaign last).
pause_all()      always allowed: it only reduces spend.
apply_change()   needs an OPTIMIZATION approval for this exact change; never raises the total budget.
"""
from __future__ import annotations

import base64
from datetime import date, datetime, timedelta, timezone
from typing import Callable

from .approvals import ApprovalRequired, ApprovalStore
from .audit import AuditLog
from .meta_client import MetaGraphClient
from .models import (AdSetPlan, Asset, CampaignPlan, CreativeVariant, Deployment, MetaConnection,
                     Recommendation)

WHATSAPP_LINK = "https://api.whatsapp.com/send"
CREATE_EDGES_WITH_STATUS = {"campaigns", "adsets", "ads"}
FIXED_OFFSETS = {"Asia/Kolkata": timedelta(hours=5, minutes=30), "UTC": timedelta(0)}

# Advantage+ creative enhancements that rewrite copy would bypass Compliance. Fill in the exact
# degrees_of_freedom_spec feature keys after sandbox verification (see docs/architecture.md), e.g.
# {"<feature_key>": {"enroll_status": "OPT_OUT"}}.
CREATIVE_FEATURE_OPT_OUTS: dict[str, dict] = {}


class ExecutionError(RuntimeError):
    pass


class GoLiveBlocked(ExecutionError):
    pass


def _tz(name: str) -> timezone:
    if name in FIXED_OFFSETS:
        return timezone(FIXED_OFFSETS[name])
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(name)  # type: ignore[return-value]
    except Exception as e:  # missing tzdata on some systems: fail loudly, never guess
        raise ExecutionError(f"Unknown timezone {name!r}: {e}")


def _meta_time(day: str, tz: timezone, end: bool = False) -> str:
    d = date.fromisoformat(day)
    t = datetime(d.year, d.month, d.day, 23, 59, 59, tzinfo=tz) if end else datetime(d.year, d.month, d.day, tzinfo=tz)
    return t.isoformat()


class ExecutionAgent:
    def __init__(self, client: MetaGraphClient, approvals: ApprovalStore, audit: AuditLog,
                 ledger: dict[str, str] | None = None, validate_first: bool = True, max_ads: int = 12):
        self.client, self.approvals, self.audit = client, approvals, audit
        self.ledger = ledger if ledger is not None else {}     # "<plan10>:<node>" -> Meta id (persist in DB)
        self.validate_first = validate_first
        self.max_ads = max_ads

    # ------------------------------------------------------------------ payload builders
    @staticmethod
    def tag(plan_hash: str, node: str) -> str:
        return f"[mao:{plan_hash[:10]}:{node}]"

    def campaign_payload(self, plan: CampaignPlan, h: str) -> dict:
        s = plan.strategy
        return {
            "name": f"Meta Ads | {s.objective.replace('OUTCOME_', '').title()} | {plan.brief.start_date} "
                    + self.tag(h, "c"),
            "objective": s.objective,
            "status": "PAUSED",
            "buying_type": "AUCTION",
            "special_ad_categories": list(plan.compliance.special_ad_categories),   # [] when none (required field)
        }

    def adset_payload(self, plan: CampaignPlan, a: AdSetPlan, campaign_id: str, conn: MetaConnection,
                      h: str, city_keys: dict[str, str] | None = None) -> dict:
        s, b = plan.strategy, plan.brief
        tz = _tz(conn.timezone)
        geo: dict = {}
        customs, cities, countries = [], [], []
        for g in a.geo:
            if g.kind == "country":
                if not g.country_code:
                    raise ExecutionError(f"Country '{g.label}' has no country code.")
                countries.append(g.country_code.upper())
                continue
            if g.kind == "radius":
                loc = {"radius": g.radius_km, "distance_unit": "kilometer"}
                if g.latitude is not None and g.longitude is not None:
                    loc.update(latitude=g.latitude, longitude=g.longitude)
                else:
                    loc["address_string"] = g.address
                customs.append(loc)
            elif g.kind == "city":
                key = g.meta_city_key or (city_keys or {}).get(g.label)
                if not key:
                    raise ExecutionError(f"City '{g.label}' has no Meta location key; resolve it first.")
                cities.append({"key": key})
        if customs:
            geo["custom_locations"] = customs
        if cities:
            geo["cities"] = cities
        if countries:
            geo["countries"] = countries
        targeting: dict = {
            "geo_locations": geo,
            "age_min": max(18, a.age_min),
            "age_max": a.age_max,
            # Must be explicit (v26 changelog); 1 = Advantage+ audience on.
            "targeting_automation": {"advantage_audience": 1 if a.advantage_audience else 0},
        }
        if a.placements == "FACEBOOK_ONLY":
            targeting["publisher_platforms"] = ["facebook"]
        payload = {
            "name": f"{a.name} " + self.tag(h, a.key),
            "campaign_id": campaign_id,
            "status": "PAUSED",
            "lifetime_budget": a.lifetime_budget_minor,       # minor units: hard ceiling on spend
            "start_time": _meta_time(b.start_date, tz),
            "end_time": _meta_time(b.end_date, tz, end=True),
            "billing_event": s.billing_event,
            "optimization_goal": s.optimization_goal,
            "bid_strategy": s.bid_strategy,
            "targeting": targeting,
        }
        if s.destination_type:
            payload["destination_type"] = s.destination_type
        if s.destination_type in ("WHATSAPP", "ON_AD") or s.objective == "OUTCOME_AWARENESS":
            payload["promoted_object"] = {"page_id": conn.page_id}
        return payload

    def creative_payload(self, plan: CampaignPlan, v: CreativeVariant, conn: MetaConnection, image_hash: str,
                         h: str) -> dict:
        dest = plan.strategy.destination_type
        link_data: dict = {"message": v.primary_text, "name": v.headline, "description": v.description,
                           "image_hash": image_hash}
        if dest == "WHATSAPP":
            link_data["link"] = WHATSAPP_LINK
            link_data["call_to_action"] = {"type": "WHATSAPP_MESSAGE", "value": {"app_destination": "WHATSAPP"}}
        elif dest == "WEBSITE":
            link_data["link"] = plan.brief.destination_url
            link_data["call_to_action"] = {"type": v.cta, "value": {"link": plan.brief.destination_url}}
        elif dest == "ON_AD":
            raise ExecutionError("Lead-form destination needs a lead_gen_form_id; the form builder is not in v1.")
        else:
            link_data["link"] = plan.brief.destination_url or WHATSAPP_LINK
        story = {"page_id": conn.page_id, "link_data": link_data}
        if conn.instagram_user_id:
            story["instagram_user_id"] = conn.instagram_user_id
        payload = {"name": f"{v.id} {v.language} " + self.tag(h, "cr_" + v.id),
                   "object_story_spec": story}
        if CREATIVE_FEATURE_OPT_OUTS:
            payload["degrees_of_freedom_spec"] = {"creative_features_spec": dict(CREATIVE_FEATURE_OPT_OUTS)}
        return payload

    # ------------------------------------------------------------------ create (step 9a)
    def create_paused(self, plan: CampaignPlan, conn: MetaConnection,
                      asset_loader: Callable[[Asset], bytes], assets: dict[str, Asset]) -> Deployment:
        h = plan.plan_hash()
        if plan.brief.simulation_only and not getattr(self.client.transport, "simulated", False):
            # Demo Mode values (budget, dates, areas) can never reach a real ad account.
            raise ExecutionError("Refusing to execute a simulation-only plan against a non-simulated Meta API.")
        self.approvals.require(plan.tenant_id, "PLAN", h)
        if plan.compliance.needs_human_review:
            self.approvals.require(plan.tenant_id, "COMPLIANCE_REVIEW", h)
        if not plan.compliance.passed or not plan.approved_creatives():
            raise ExecutionError("Plan has no compliance-approved creatives.")
        if conn.tenant_id != plan.tenant_id:
            raise ExecutionError("Connection belongs to a different tenant.")
        act = conn.ad_account_id
        dep = Deployment(tenant_id=plan.tenant_id, plan_hash=h, ad_account_id=act)
        self.audit.record(plan.tenant_id, "executor", "deployment.start", {"plan_hash": h})

        # Resolve city keys (targeting search) into a local map: the approved plan is never mutated.
        city_keys: dict[str, str] = {}
        for a in plan.strategy.ad_sets:
            for g in a.geo:
                if g.kind == "city" and not g.meta_city_key and g.label not in city_keys:
                    res = self.client.get("search", {"type": "adgeolocation", "location_types": ["city"],
                                                     "q": g.label, "country_code": "IN"})
                    match = next((d for d in res.get("data", []) if d.get("name", "").lower() == g.label.lower()), None)
                    if not match:
                        raise ExecutionError(f"Could not resolve Meta city key for '{g.label}'")
                    city_keys[g.label] = match["key"]

        dep.campaign_id = self._create(act, "campaigns", self.campaign_payload(plan, h), h, "c")
        for a in plan.strategy.ad_sets:
            dep.adset_ids[a.key] = self._create(act, "adsets", self.adset_payload(plan, a, dep.campaign_id, conn, h, city_keys), h, a.key)
            dep.lifetime_budget_total_minor += a.lifetime_budget_minor
        if dep.lifetime_budget_total_minor != plan.strategy.total_budget_minor:
            raise ExecutionError("Ad set budgets do not add up to the approved total.")

        creatives = plan.approved_creatives()
        if len(creatives) * len(plan.strategy.ad_sets) > self.max_ads:
            creatives = creatives[: max(1, self.max_ads // len(plan.strategy.ad_sets))]
        for v in creatives:
            asset = assets[v.asset_ids[0]]
            if not asset.ownership_confirmed:
                raise ExecutionError(f"Asset {asset.id} is not ownership-confirmed")
            img_node = "img_" + asset.id
            if img_node not in dep.image_hashes:
                key = f"{h[:10]}:{img_node}"
                if key in self.ledger:
                    dep.image_hashes[img_node] = self.ledger[key]
                else:
                    res = self.client.post(f"{act}/adimages", {"bytes": base64.b64encode(asset_loader(asset)).decode()})
                    image_hash = next(iter(res["images"].values()))["hash"]
                    self.ledger[key] = image_hash
                    dep.image_hashes[img_node] = image_hash
            dep.creative_ids[v.id] = self._create(act, "adcreatives",
                                                  self.creative_payload(plan, v, conn, dep.image_hashes[img_node], h),
                                                  h, "cr_" + v.id)
            for a in plan.strategy.ad_sets:
                node = f"ad_{a.key}_{v.id}"
                dep.ad_ids[node] = self._create(act, "ads", {
                    "name": f"{v.id} {v.language} | {a.key} " + self.tag(h, node),
                    "adset_id": dep.adset_ids[a.key],
                    "creative": {"creative_id": dep.creative_ids[v.id]},
                    "status": "PAUSED",
                }, h, node)
        dep.status = "CREATED_PAUSED"
        self.audit.record(plan.tenant_id, "executor", "deployment.created_paused",
                          {"deployment_hash": dep.deployment_hash(), "campaign_id": dep.campaign_id,
                           "lifetime_budget_total_minor": dep.lifetime_budget_total_minor})
        return dep

    def _create(self, act: str, edge: str, payload: dict, plan_hash: str, node: str) -> str:
        key = f"{plan_hash[:10]}:{node}"
        if key in self.ledger:
            return self.ledger[key]
        if edge in CREATE_EDGES_WITH_STATUS and payload.get("status") != "PAUSED":
            raise ExecutionError(f"Refusing to create {edge} with status {payload.get('status')!r}; must be PAUSED.")
        tag = self.tag(plan_hash, node)
        if edge in CREATE_EDGES_WITH_STATUS:     # recover from a crash between Meta's create and our ledger write
            found = self.client.get(f"{act}/{edge}", {"fields": ["id", "name"],
                                                      "filtering": [{"field": "name", "operator": "CONTAIN", "value": tag}]})
            if found.get("data"):
                oid = found["data"][0]["id"]
                self.client.guard.register(oid)
                self.ledger[key] = oid
                return oid
        if self.validate_first:
            self.client.post(f"{act}/{edge}", dict(payload, execution_options=["validate_only"]))
        oid = self.client.post(f"{act}/{edge}", payload)["id"]
        self.client.guard.register(oid)
        self.ledger[key] = oid
        return oid

    # ------------------------------------------------------------------ go live (step 9b)
    def go_live(self, dep: Deployment) -> Deployment:
        appr = self.approvals.require(dep.tenant_id, "GO_LIVE", dep.deployment_hash())
        if appr.max_spend_minor is None or appr.max_spend_minor < dep.lifetime_budget_total_minor:
            raise ApprovalRequired("Go-live approval's spend cap is below the deployment's lifetime budget.")
        rejected = []
        for node, ad_id in dep.ad_ids.items():
            st = self.client.get(ad_id, {"fields": ["effective_status", "ad_review_feedback"]})
            if st.get("effective_status") == "DISAPPROVED":
                rejected.append({"node": node, "feedback": st.get("ad_review_feedback")})
        if rejected:
            self.audit.record(dep.tenant_id, "executor", "golive.blocked", {"rejected": rejected})
            raise GoLiveBlocked(f"{len(rejected)} ad(s) disapproved by Meta: {rejected}")
        for ad_id in dep.ad_ids.values():
            self.client.post(ad_id, {"status": "ACTIVE"})
        for adset_id in dep.adset_ids.values():
            self.client.post(adset_id, {"status": "ACTIVE"})
        self.client.post(dep.campaign_id, {"status": "ACTIVE"})       # master switch last
        dep.status = "LIVE"
        self.audit.record(dep.tenant_id, "executor", "golive.done",
                          {"campaign_id": dep.campaign_id, "approval_id": appr.id, "max_spend_minor": appr.max_spend_minor})
        return dep

    def pause_all(self, dep: Deployment, reason: str, actor: str = "system") -> Deployment:
        self.client.post(dep.campaign_id, {"status": "PAUSED"})
        dep.status = "PAUSED"
        self.audit.record(dep.tenant_id, actor, "campaign.paused", {"campaign_id": dep.campaign_id, "reason": reason})
        return dep

    # ------------------------------------------------------------------ optimization changes (step 13)
    def apply_change(self, dep: Deployment, rec: Recommendation) -> None:
        self.approvals.require(dep.tenant_id, "OPTIMIZATION", rec.change_hash())
        action = rec.change.get("action")
        if action == "pause_ad":
            self.client.post(dep.ad_ids[rec.target_key], {"status": "PAUSED"})
        elif action == "pause_campaign":
            self.pause_all(dep, reason=f"approved recommendation {rec.id}", actor="owner")
        elif action == "shift_budget":
            new = rec.change["lifetime_budgets_minor"]          # {adset_key: new lifetime budget}
            if set(new) != set(dep.adset_ids):
                raise ExecutionError("Budget shift must cover every ad set.")
            if sum(new.values()) > dep.lifetime_budget_total_minor:
                raise ExecutionError("Budget shift would raise the approved total.")
            for key, amount in new.items():
                self.client.post(dep.adset_ids[key], {"lifetime_budget": int(amount)})
        else:
            raise ExecutionError(f"Unsupported change action {action!r}")
        self.audit.record(dep.tenant_id, "executor", "optimization.applied",
                          {"recommendation_id": rec.id, "change": rec.change})
