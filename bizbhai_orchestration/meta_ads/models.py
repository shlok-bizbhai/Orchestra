"""Data model for the Meta Ads orchestration module.

Money is always integer minor units (paise for INR). Floats are never used for money.
Every fact that can appear in an ad carries a provenance so Compliance can tell
owner-confirmed facts from AI Discovery suggestions.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class StrEnum(str, Enum):
    def __str__(self) -> str:  # json + f-strings show the value
        return self.value


class Provenance(StrEnum):
    OWNER_CONFIRMED = "OWNER_CONFIRMED"                  # confirmed by the owner; the only status ads may state
    SOURCE_DOCUMENT_DRAFT = "SOURCE_DOCUMENT_DRAFT"      # in an intake/discovery draft; owner confirmation pending
    OWNER_APPROVAL_REQUIRED = "OWNER_APPROVAL_REQUIRED"  # flagged in the source docs: never publish until approved
    AI_DISCOVERY_SUGGESTION = "AI_DISCOVERY_SUGGESTION"  # AI Discovery idea (angle, keyword, positioning), not a fact
    DISCOVERY_FACT = "DISCOVERY_FACT"                    # seen on a public page (about competitors / market)
    AI_GENERATED = "AI_GENERATED"                        # produced by an agent in this module
    SIMULATION_ONLY = "SIMULATION_ONLY"                  # Demo Mode stand-in; can never reach a live campaign
    NOT_PROVIDED = "NOT_PROVIDED"                        # field left empty in the source documents


# --------------------------------------------------------------------------- client profile

@dataclass
class Service:
    name: str
    description: str = ""
    price_minor: int | None = None       # None = price on request
    price_unit: str = ""                 # e.g. "month", "session"
    price_is_sample: bool = False        # demo / placeholder prices may never appear in live ads
    setup_fee_minor: int | None = None   # one-off setup fee, if any
    price_provenance: Provenance = Provenance.OWNER_CONFIRMED   # prices are usable in ads only when OWNER_CONFIRMED
    price_note: str = ""                 # e.g. "GST treatment and setup-fee terms not confirmed"


@dataclass
class Offer:
    id: str
    text: str                            # exactly as the owner confirmed it, e.g. "Free plant survey"
    valid_from: str | None = None        # ISO date
    valid_to: str | None = None
    provenance: Provenance = Provenance.OWNER_CONFIRMED
    patterns: list[str] = field(default_factory=list)   # regexes that detect this offer in copy (blocks unapproved use)
    note: str = ""


@dataclass
class Claim:
    """An owner-confirmed statement an ad may make (USP, certification, partnership, testimonial)."""
    id: str
    text: str
    kind: str = "usp"                    # usp | certification | partnership | testimonial | rating | growth | case_study | other
    evidence: str = ""                   # where it was seen / confirmed (intake field, document id)
    provenance: Provenance = Provenance.OWNER_CONFIRMED
    patterns: list[str] = field(default_factory=list)   # regexes that detect this claim in copy (blocks unapproved use)


@dataclass
class Asset:
    id: str
    kind: str                            # image | video | logo
    path: str
    caption: str = ""
    ownership_confirmed: bool = False
    source: str = "client_upload"        # client_upload | stock_licensed | website_scrape | discovery | competitor |
                                         # ai_generated | simulation_placeholder (Demo Mode only)


@dataclass
class Consents:
    content_ownership: bool = False
    public_research: bool = False
    approval_before_publishing: bool = True
    advertising_authorisation: bool = False   # NEW consent required by this module (see docs/architecture.md)
    ads_module_approved: bool = False         # owner approved using the ads module


@dataclass
class ClientProfile:
    tenant_id: str
    business_name: str
    category: str                        # normalised category key, see policy_pack.CATEGORY_KEYS
    city: str
    state: str = ""
    customers_visit: bool = True
    address: str = ""
    latitude: float | None = None
    longitude: float | None = None
    service_areas: list[str] = field(default_factory=list)
    phone: str = ""
    whatsapp: str = ""
    website_url: str = ""
    booking_url: str = ""
    description: str = ""
    brand_tone: str = ""
    languages: list[str] = field(default_factory=lambda: ["English"])
    target_customers: str = ""
    goals: list[str] = field(default_factory=list)
    services: list[Service] = field(default_factory=list)
    offers: list[Offer] = field(default_factory=list)
    claims: list[Claim] = field(default_factory=list)
    assets: list[Asset] = field(default_factory=list)
    consents: Consents = field(default_factory=Consents)
    plan_tier: str = ""
    discovery_keywords: list[str] = field(default_factory=list)
    discovery_angles: list[str] = field(default_factory=list)      # AI_DISCOVERY_SUGGESTION only — angle ideas, not facts
    competitor_names: list[str] = field(default_factory=list)      # for avoidance checks
    restricted_names: list[str] = field(default_factory=list)      # third parties that must not be named (e.g. as partners)
    discovery_status: str = "approved"
    is_demo: bool = False                # demo or simulation data: can never run live
    business_model: str = ""             # "B2B" | "B2C"
    intake_confirmed: bool = False       # owner has confirmed the Business Intake record
    landing_page_verified: bool = False  # website destination checked (renders, fast, matches the ad)
    field_provenance: dict[str, str] = field(default_factory=dict)  # field name -> Provenance value
    notes: dict[str, str] = field(default_factory=dict)            # field name -> confirmation note

    def provenance_of(self, field_name: str) -> str:
        return self.field_provenance.get(field_name, Provenance.OWNER_CONFIRMED.value)

    def usable_claims(self) -> list["Claim"]:
        return [c for c in self.claims if c.provenance == Provenance.OWNER_CONFIRMED]

    def usable_offers(self) -> list["Offer"]:
        return [o for o in self.offers if o.provenance == Provenance.OWNER_CONFIRMED]

    def usable_asset_sources(self) -> set[str]:
        # Simulation placeholders only count on demo/simulation profiles, which can never run live.
        return set(USABLE_ASSET_SOURCES) | ({"simulation_placeholder"} if self.is_demo else set())

    def usable_assets(self) -> list["Asset"]:
        ok = self.usable_asset_sources()
        return [a for a in self.assets if a.ownership_confirmed and a.source in ok and a.kind in ("image", "video")]


USABLE_ASSET_SOURCES = ("client_upload", "stock_licensed")


# --------------------------------------------------------------------------- meta connection + brief

@dataclass
class MetaConnection:
    tenant_id: str
    token_status: str = "missing"        # valid | missing | expired | revoked
    business_id: str = ""
    ad_account_id: str = ""              # "act_123..."
    ad_account_status: int | None = None # Meta account_status: 1 = ACTIVE
    currency: str = "INR"
    timezone: str = "Asia/Kolkata"
    min_daily_budget_minor: int | None = None
    payment_method_on_file: bool = False
    page_id: str = ""
    instagram_user_id: str = ""
    whatsapp_linked_to_page: bool = False
    pixel_id: str = ""
    granted_permissions: list[str] = field(default_factory=list)

    def allowed_ids(self) -> set[str]:
        ids = {self.ad_account_id, self.page_id, self.instagram_user_id, self.business_id, self.pixel_id}
        return {i for i in ids if i}


class Destination(StrEnum):
    WHATSAPP = "WHATSAPP"
    LEAD_FORM = "LEAD_FORM"
    WEBSITE = "WEBSITE"
    NONE = "NONE"                        # awareness


@dataclass
class GeoTarget:
    kind: str                            # "radius" | "city" | "country"
    label: str
    radius_km: float | None = None       # Meta allows 1-80 km
    latitude: float | None = None
    longitude: float | None = None
    address: str = ""
    meta_city_key: str = ""              # Meta location key, resolved via targeting search
    country_code: str = ""               # ISO country code for kind="country", e.g. "IN"
    provenance: Provenance = Provenance.OWNER_CONFIRMED


@dataclass
class CampaignBrief:
    """What the owner asked for. Budgets and dates only ever come from here."""
    goal: str = ""                       # more_bookings | whatsapp_conversations | more_leads | website_visits | awareness
    goal_provenance: Provenance = Provenance.OWNER_CONFIRMED   # AI_GENERATED when only recommended by this module
    destination: Destination | None = None
    total_budget_minor: int | None = None
    max_daily_budget_minor: int | None = None
    start_date: str = ""                 # ISO date
    end_date: str = ""
    geo: list[GeoTarget] = field(default_factory=list)
    destination_url: str = ""
    languages: list[str] = field(default_factory=list)
    featured_service: str = ""
    featured_offer_id: str = ""
    simulation_only: bool = False        # Demo Mode stand-in values: readiness blocks live mode, executor
                                         # refuses to run it against anything but the simulated Meta API


# --------------------------------------------------------------------------- agent outputs

class ReadinessStatus(StrEnum):
    READY = "READY"
    NEEDS_INFORMATION = "NEEDS_INFORMATION"
    BLOCKED = "BLOCKED"


@dataclass
class ReadinessIssue:
    code: str
    severity: str                        # blocker | missing | warning
    field: str
    message: str
    fix: str = ""


@dataclass
class ReadinessReport:
    status: ReadinessStatus
    mode: str
    issues: list[ReadinessIssue]
    checked_at: str


@dataclass
class KPI:
    name: str
    definition: str
    basis: str                           # measured | derived | estimated


@dataclass
class AdSetPlan:
    key: str                             # stable node key, e.g. "as1"
    name: str
    audience_description: str
    geo: list[GeoTarget]
    age_min: int = 18
    age_max: int = 65
    advantage_audience: bool = True
    placements: str = "ADVANTAGE_PLUS"   # ADVANTAGE_PLUS | FACEBOOK_ONLY
    budget_share_bp: int = 10000         # basis points of total budget
    lifetime_budget_minor: int = 0


@dataclass
class CampaignStrategy:
    objective: str
    optimization_goal: str
    destination_type: str
    billing_event: str
    bid_strategy: str
    special_ad_categories: list[str]
    ad_sets: list[AdSetPlan]
    duration_days: int
    total_budget_minor: int
    kpis: list[KPI]
    rationale: str
    creative_angles: list[str]
    assumptions_to_confirm: list[str]
    risks: list[str]


@dataclass
class CreativeVariant:
    id: str
    language: str
    angle: str
    primary_text: str
    headline: str
    description: str
    cta: str                             # Meta CTA type, e.g. WHATSAPP_MESSAGE, LEARN_MORE, SIGN_UP, BOOK_NOW
    visual_concept: str
    asset_ids: list[str]
    claim_ids: list[str]
    provenance: Provenance = Provenance.AI_GENERATED


@dataclass
class ComplianceFinding:
    variant_id: str                      # "*" for plan-level findings
    rule_id: str
    severity: str                        # BLOCK | REVIEW | INFO
    excerpt: str
    message: str
    policy_url: str = ""
    source: str = "rules"                # rules | claude


@dataclass
class ComplianceReport:
    passed: bool
    findings: list[ComplianceFinding]
    approved_variant_ids: list[str]
    blocked_variant_ids: list[str]
    special_ad_categories: list[str]
    needs_human_review: bool
    policy_pack_version: str
    reviewed_at: str


@dataclass
class CampaignPlan:
    tenant_id: str
    brief: CampaignBrief
    strategy: CampaignStrategy
    creatives: list[CreativeVariant]
    compliance: ComplianceReport

    def approved_creatives(self) -> list[CreativeVariant]:
        ok = set(self.compliance.approved_variant_ids)
        return [c for c in self.creatives if c.id in ok]

    def plan_hash(self) -> str:
        """Hash of exactly what the owner approves. Any edit -> new hash -> approval invalid."""
        material = {
            "tenant": self.tenant_id,
            "brief": to_jsonable(self.brief),
            "strategy": to_jsonable(self.strategy),
            "creatives": [to_jsonable(c) for c in self.approved_creatives()],
            "special_ad_categories": self.compliance.special_ad_categories,
        }
        return sha256_json(material)


@dataclass
class Deployment:
    tenant_id: str
    plan_hash: str
    ad_account_id: str
    campaign_id: str = ""
    adset_ids: dict[str, str] = field(default_factory=dict)      # node key -> Meta id
    creative_ids: dict[str, str] = field(default_factory=dict)
    ad_ids: dict[str, str] = field(default_factory=dict)
    image_hashes: dict[str, str] = field(default_factory=dict)
    lifetime_budget_total_minor: int = 0
    status: str = "CREATED_PAUSED"

    def deployment_hash(self) -> str:
        return sha256_json({
            "tenant": self.tenant_id, "plan": self.plan_hash, "account": self.ad_account_id,
            "campaign": self.campaign_id, "adsets": self.adset_ids, "ads": self.ad_ids,
            "budget": self.lifetime_budget_total_minor,
        })


@dataclass
class Recommendation:
    id: str
    rule: str
    target_level: str                    # ad | adset | campaign
    target_key: str                      # node key in the deployment
    summary: str
    evidence: dict[str, Any]
    change: dict[str, Any]               # machine-applicable change, e.g. {"action": "pause"}
    risk: str = "low"
    requires_approval: bool = True

    def change_hash(self) -> str:
        return sha256_json({"id": self.id, "target": self.target_key, "change": self.change})


# --------------------------------------------------------------------------- helpers

def to_jsonable(obj: Any) -> Any:
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return {k: to_jsonable(v) for k, v in dataclasses.asdict(obj).items()}
    if isinstance(obj, Enum):
        return obj.value
    if isinstance(obj, dict):
        return {str(k): to_jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [to_jsonable(v) for v in obj]
    return obj


def canonical_json(obj: Any) -> str:
    return json.dumps(to_jsonable(obj), sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha256_json(obj: Any) -> str:
    return hashlib.sha256(canonical_json(obj).encode("utf-8")).hexdigest()


def format_inr(minor: int | None) -> str:
    if minor is None:
        return "—"
    rupees, paise = divmod(int(minor), 100)
    s = f"{rupees:,}"
    return f"Rs {s}" if paise == 0 else f"Rs {s}.{paise:02d}"
