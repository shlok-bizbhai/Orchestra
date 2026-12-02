"""Agent B — Campaign Strategy.

Code decides structure and every number (objective, optimization goal, budget split, geography,
age floor, placements, duration). Claude writes the reasoning text: rationale, audience
descriptions, creative angles, risks and assumptions to confirm. Any number Claude returns
is ignored.
"""
from __future__ import annotations

import json
from datetime import date

from . import policy_pack as pp
from .llm import LLM, SHARED_RULES
from .models import (KPI, AdSetPlan, CampaignBrief, CampaignStrategy, ClientProfile, Destination,
                     MetaConnection, to_jsonable)

# (goal, destination) -> (objective, optimization_goal, destination_type, result_kpi)
# Checked against Meta docs 2026-11-06, not against a live account. Unverified points: docs/architecture.md.
OBJECTIVE_TABLE: dict[tuple[str, str], tuple[str, str, str, str]] = {
    ("more_bookings", "WHATSAPP"): ("OUTCOME_ENGAGEMENT", "CONVERSATIONS", "WHATSAPP", "conversations_started"),
    ("whatsapp_conversations", "WHATSAPP"): ("OUTCOME_ENGAGEMENT", "CONVERSATIONS", "WHATSAPP", "conversations_started"),
    ("more_leads", "WHATSAPP"): ("OUTCOME_LEADS", "CONVERSATIONS", "WHATSAPP", "conversations_started"),
    ("more_leads", "LEAD_FORM"): ("OUTCOME_LEADS", "LEAD_GENERATION", "ON_AD", "leads"),
    ("more_bookings", "LEAD_FORM"): ("OUTCOME_LEADS", "LEAD_GENERATION", "ON_AD", "leads"),
    ("website_visits", "WEBSITE"): ("OUTCOME_TRAFFIC", "LANDING_PAGE_VIEWS", "WEBSITE", "landing_page_views"),
    ("more_bookings", "WEBSITE"): ("OUTCOME_TRAFFIC", "LANDING_PAGE_VIEWS", "WEBSITE", "landing_page_views"),
    ("awareness", "NONE"): ("OUTCOME_AWARENESS", "REACH", "", "reach"),
}

RESULT_KPI_DEFS = {
    "conversations_started": "Number of people who started a WhatsApp chat with the business from the ad.",
    "leads": "Number of people who submitted the instant form.",
    "landing_page_views": "Number of people who clicked and the website actually loaded.",
    "reach": "Estimated number of people who saw the ad at least once.",
}

# Below this many rupees per day, one ad set only (splitting a thin budget slows Meta's learning).
SINGLE_ADSET_BELOW_DAILY_MINOR = 1_000_00

STRATEGY_SCHEMA = {
    "type": "object",
    "properties": {
        "rationale": {"type": "string"},
        "audience_descriptions": {"type": "array", "items": {"type": "string"}},
        "creative_angles": {"type": "array", "items": {"type": "string"}},
        "assumptions_to_confirm": {"type": "array", "items": {"type": "string"}},
        "risks": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["rationale", "audience_descriptions", "creative_angles", "assumptions_to_confirm", "risks"],
    "additionalProperties": False,
}

STRATEGY_SYSTEM = f"""You are a Meta Ads strategist for small local businesses in India.
You receive a business profile and a fixed campaign structure chosen by the system.
Explain the plan in simple language an Indian small-business owner understands, describe who each ad set
is for, suggest creative angles, list assumptions the owner must confirm, and list honest risks
(e.g. small budgets learn slowly; results vary by season, offer and location).
{SHARED_RULES}"""


class StrategyAgent:
    def __init__(self, llm: LLM):
        self.llm = llm

    def propose(self, profile: ClientProfile, brief: CampaignBrief, conn: MetaConnection | None) -> CampaignStrategy:
        dest = str(brief.destination or Destination.NONE)
        key = (brief.goal, dest)
        if key not in OBJECTIVE_TABLE:
            raise ValueError(f"No objective mapping for goal={brief.goal!r} destination={dest!r}")
        objective, opt_goal, dest_type, result_kpi = OBJECTIVE_TABLE[key]
        if opt_goal == "LANDING_PAGE_VIEWS" and not (conn and conn.pixel_id):
            opt_goal = "LINK_CLICKS"          # landing page views need a pixel on the site

        days = (date.fromisoformat(brief.end_date) - date.fromisoformat(brief.start_date)).days + 1
        total = int(brief.total_budget_minor or 0)
        placements = "ADVANTAGE_PLUS" if (conn and conn.instagram_user_id) else "FACEBOOK_ONLY"

        geo = list(brief.geo)
        split = total // days >= SINGLE_ADSET_BELOW_DAILY_MINOR and len(geo) >= 2
        if split:
            # One ad set per confirmed area, equal split; remainder to the first so totals are exact.
            n = len(geo)
            share = 10000 // n
            ad_sets = [AdSetPlan(key=f"as{i + 1}", name=f"{profile.business_name} | {g.label}",
                                 audience_description="", geo=[g], budget_share_bp=share,
                                 placements=placements) for i, g in enumerate(geo)]
            ad_sets[0].budget_share_bp += 10000 - share * n
        else:
            ad_sets = [AdSetPlan(key="as1", name=f"{profile.business_name} | {', '.join(g.label for g in geo)}",
                                 audience_description="", geo=geo, placements=placements)]
        allocated = 0
        for a in ad_sets:
            a.lifetime_budget_minor = total * a.budget_share_bp // 10000
            allocated += a.lifetime_budget_minor
        ad_sets[0].lifetime_budget_minor += total - allocated   # rounding remainder

        kpis = [KPI(result_kpi, RESULT_KPI_DEFS[result_kpi], "measured" if result_kpi != "reach" else "estimated"),
                KPI("cost_per_result", "Spend divided by results.", "derived"),
                KPI("link_ctr", "Link clicks divided by impressions.", "derived"),
                KPI("cpm", "Cost per 1,000 impressions.", "derived"),
                KPI("frequency", "Average times each person saw the ad.", "estimated")]

        llm_out = self.llm.generate_json(
            task="strategy", system=STRATEGY_SYSTEM, schema=STRATEGY_SCHEMA, effort="medium",
            prompt=self._prompt(profile, brief, objective, opt_goal, ad_sets, days),
        )
        descs = list(llm_out.get("audience_descriptions", []))
        who = ("Small and local business owners and decision-makers, 18+"
               if profile.business_model == "B2B" else "Adults 18+")
        for i, a in enumerate(ad_sets):
            a.audience_description = descs[i] if i < len(descs) else (
                f"{who} in {', '.join(g.label for g in a.geo)}; Advantage+ audience finds likely customers.")

        return CampaignStrategy(
            objective=objective, optimization_goal=opt_goal, destination_type=dest_type,
            billing_event="IMPRESSIONS", bid_strategy="LOWEST_COST_WITHOUT_CAP",
            special_ad_categories=[], ad_sets=ad_sets, duration_days=days, total_budget_minor=total,
            kpis=kpis, rationale=llm_out.get("rationale", ""),
            creative_angles=list(llm_out.get("creative_angles", [])),
            assumptions_to_confirm=list(llm_out.get("assumptions_to_confirm", [])),
            risks=list(llm_out.get("risks", [])) + [
                "Results depend on the offer, location, season, budget and follow-up on WhatsApp; "
                "no outcome is guaranteed."],
        )

    @staticmethod
    def _prompt(profile, brief, objective, opt_goal, ad_sets, days) -> str:
        p = profile.provenance_of
        facts = {
            "business_name": profile.business_name,
            "business_model": profile.business_model or "B2C",
            "category": pp.CATEGORY_KEYS.get(profile.category, {}).get("label", profile.category),
            "city": profile.city or "Not provided",
            f"description [{p('description')}]": profile.description,
            f"target_customers [{p('target_customers')}]": profile.target_customers,
            "services": [s.name for s in profile.services],
            "offers [OWNER_CONFIRMED]": [o.text for o in profile.usable_offers()],
            "usps [OWNER_CONFIRMED]": [c.text for c in profile.usable_claims() if c.kind == "usp"],
            "NOT approved - never use as facts": [c.text for c in list(profile.claims) + list(profile.offers)
                                                  if c.provenance != "OWNER_CONFIRMED"],
            "brand_tone": profile.brand_tone,
            "owner_goals": profile.goals or "Not provided",
            "angle_ideas [AI_DISCOVERY_SUGGESTION - not facts]": profile.discovery_angles,
        }
        structure = {
            "objective": objective, "optimization_goal": opt_goal, "duration_days": days,
            "ad_sets": [{"key": a.key, "areas": [g.label for g in a.geo]} for a in ad_sets],
            "destination": str(brief.destination),
        }
        return ("Business profile:\n" + json.dumps(facts, ensure_ascii=False, indent=1) +
                "\n\nFixed campaign structure (do not change):\n" + json.dumps(structure, indent=1) +
                f"\n\nReturn one audience description per ad set ({len(ad_sets)} total), in order.")


def strategy_summary(s: CampaignStrategy) -> dict:
    return to_jsonable(s)
