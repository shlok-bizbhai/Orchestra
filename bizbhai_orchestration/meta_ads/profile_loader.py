"""Build ClientProfile / MetaConnection / CampaignBrief from JSON.

The JSON holds the business intake fields plus discovery outputs. See demo/fictional_business.json.
Any field may be given plainly ("city": "<city>") or with provenance:
    "whatsapp": {"value": "+1 202-555-0143", "provenance": "SOURCE_DOCUMENT_DRAFT", "note": "availability to confirm"}
A null value means the field was not provided and stays missing. Keys starting with "_" are comments.
Only OWNER_CONFIRMED claims, offers and prices can ever be used in ads (enforced by Compliance).
"""
from __future__ import annotations

import copy
from dataclasses import fields as dc_fields

from .models import (Asset, CampaignBrief, Claim, ClientProfile, Consents, Destination, GeoTarget, MetaConnection,
                     Offer, Provenance, Service)

TRACKED_FIELDS = ("business_name", "category", "city", "state", "customers_visit", "address", "phone", "whatsapp",
                  "email", "website_url", "booking_url", "description", "brand_tone", "languages",
                  "target_customers", "goals", "service_areas", "business_model")


def _clean(d: dict, cls) -> dict:
    """Drop comment keys and keys the dataclass does not know; convert provenance strings."""
    names = {f.name for f in dc_fields(cls)}
    out = {k: v for k, v in d.items() if not k.startswith("_") and k in names}
    for k in ("provenance", "price_provenance"):
        if k in out and isinstance(out[k], str):
            out[k] = Provenance(out[k])
    return out


def _unwrap(raw, default):
    """-> (value, provenance or None, note)."""
    if isinstance(raw, dict) and "value" in raw:
        val = raw["value"]
        prov = raw.get("provenance") or (Provenance.NOT_PROVIDED.value if val in (None, "", []) else None)
        return (default if val is None else val), prov, raw.get("note", "")
    if raw is None:
        return default, Provenance.NOT_PROVIDED.value, ""
    return raw, None, ""


def load_profile(d: dict) -> ClientProfile:
    d = copy.deepcopy(d)            # never share mutable lists with the caller's data
    defaults = {"customers_visit": True, "languages": ["English"], "goals": [], "service_areas": []}
    values, provenance, notes = {}, {}, {}
    for f in TRACKED_FIELDS:
        if f not in d:
            values[f] = defaults.get(f, "")
            continue
        val, prov, note = _unwrap(d[f], defaults.get(f, ""))
        values[f] = val
        if prov:
            provenance[f] = prov
        if note:
            notes[f] = note
    disc = d.get("discovery", {})
    return ClientProfile(
        tenant_id=d["tenant_id"], business_name=values["business_name"], category=values["category"],
        city=values["city"], state=values["state"], customers_visit=values["customers_visit"],
        address=values["address"], latitude=d.get("latitude"), longitude=d.get("longitude"),
        service_areas=values["service_areas"], phone=values["phone"], whatsapp=values["whatsapp"],
        website_url=values["website_url"], booking_url=values["booking_url"],
        description=values["description"], brand_tone=values["brand_tone"],
        languages=values["languages"], target_customers=values["target_customers"], goals=values["goals"],
        services=[Service(**_clean(s, Service)) for s in d.get("services", [])],
        offers=[Offer(**_clean(o, Offer)) for o in d.get("offers", [])],
        claims=[Claim(**_clean(c, Claim)) for c in d.get("claims", [])],
        assets=[Asset(**_clean(a, Asset)) for a in d.get("assets", [])],
        consents=Consents(**_clean(d.get("consents", {}), Consents)),
        plan_tier=d.get("plan_tier", ""),
        discovery_keywords=disc.get("keywords", []),
        discovery_angles=disc.get("angles", []),
        competitor_names=disc.get("competitor_names", []),
        restricted_names=d.get("restricted_names", []),
        discovery_status=disc.get("status", "approved"),
        is_demo=d.get("is_demo", False),
        business_model=values["business_model"],
        intake_confirmed=d.get("intake_confirmed", False),
        landing_page_verified=d.get("landing_page_verified", False),
        field_provenance=provenance, notes=notes,
    )


def load_connection(d: dict | None) -> MetaConnection | None:
    return MetaConnection(**_clean(copy.deepcopy(d), MetaConnection)) if d else None


def load_brief(d: dict | None) -> CampaignBrief:
    d = copy.deepcopy(d or {})
    geo = [GeoTarget(**{**_clean(g, GeoTarget), "provenance": Provenance(g.get("provenance", "OWNER_CONFIRMED"))})
           for g in d.get("geo", [])]
    dest = d.get("destination")
    return CampaignBrief(
        goal=d.get("goal") or "", destination=Destination(dest) if dest else None,
        goal_provenance=Provenance(d.get("goal_provenance", "OWNER_CONFIRMED")),
        total_budget_minor=d.get("total_budget_minor"), max_daily_budget_minor=d.get("max_daily_budget_minor"),
        start_date=d.get("start_date") or "", end_date=d.get("end_date") or "", geo=geo,
        destination_url=d.get("destination_url") or "", languages=d.get("languages", []),
        featured_service=d.get("featured_service") or "", featured_offer_id=d.get("featured_offer_id") or "",
        simulation_only=bool(d.get("simulation_only", False)),
    )
