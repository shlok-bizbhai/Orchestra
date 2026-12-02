"""Versioned compliance rule pack.

Each rule links to the Meta Advertising Standards section it enforces and records when that
link was last checked. Compliance fails closed if the pack is older than MAX_PACK_AGE_DAYS.
Rules are edited by humans only — the policy-diff job opens review tasks, it never edits this file.

These rules are a pre-filter. Meta still reviews every ad. India notes are flags for human
review, not legal advice.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

PACK_VERSION = "2026-11-07.1"          # .1: FREE_OFFER rule (Meta links unchanged; last verified below)
PACK_LAST_VERIFIED = "2026-11-06"
MAX_PACK_AGE_DAYS = 30

ADS = "https://transparency.meta.com/policies/ad-standards/"
URL_PROHIBITED_PRACTICES = ADS + "deceptive-content/prohibited-commercial-practices/"
URL_HEALTH = ADS + "restricted-goods-services/health-wellness/"
URL_DRUGS = ADS + "restricted-goods-services/drugs-pharmaceuticals/"
URL_FINANCIAL = ADS + "restricted-goods-services/financial-services/"
URL_PERSONAL_ATTR = ADS + "objectionable-content/privacy-violations-personal-attributes/"
URL_IP = ADS + "intellectual-property-infringement/third-party-infringement/"
URL_DISCRIMINATION = ADS + "unacceptable-content/discriminatory-practices/"
URL_SAC = "https://developers.facebook.com/documentation/ads-commerce/marketing-api/audiences/special-ad-category"

# Supported business categories. Values: regulated -> always human review.
CATEGORY_KEYS: dict[str, dict] = {
    "jewellery":      {"regulated": False, "health": False, "label": "Jewellery shop"},
    "restaurant":     {"regulated": False, "health": False, "label": "Restaurant"},
    "clinic":         {"regulated": True,  "health": True,  "label": "Clinic"},
    "dentist":        {"regulated": True,  "health": True,  "label": "Dentist"},
    "yoga_wellness":  {"regulated": False, "health": True,  "label": "Yoga & wellness"},
    "salon":          {"regulated": False, "health": False, "label": "Salon"},
    "boutique":       {"regulated": False, "health": False, "label": "Boutique"},
    "grocery":        {"regulated": False, "health": False, "label": "Grocery store"},
    "pharmacy":       {"regulated": True,  "health": True,  "label": "Pharmacy"},
    "coaching":       {"regulated": True,  "health": False, "label": "Coaching centre"},
    "local_services": {"regulated": False, "health": False, "label": "Local services"},
    "marketing_agency": {"regulated": False, "health": False, "label": "Marketing agency"},
}

REGULATED_REVIEW_NOTES = {
    "clinic": "Doctors' professional-conduct rules restrict self-promotion; Drugs and Magic Remedies "
              "(Objectionable Advertisements) Act 1954 restricts cure/treatment claims. Human + legal review.",
    "dentist": "Dental professional-conduct rules restrict advertising; no outcome or cure claims. Human + legal review.",
    "pharmacy": "Meta Drugs & Pharmaceuticals policy; promote the store (location, hours, delivery), never specific "
                "prescription drugs. Human + legal review.",
    "coaching": "CCPA guidelines on misleading advertising in the coaching sector: no unverified ranks, selections "
                "or guaranteed results. Human review.",
}

# Permissions the Business Integration System User token must carry.
REQUIRED_PERMISSIONS = [
    "ads_management", "ads_read", "business_management",
    "pages_show_list", "pages_read_engagement", "pages_manage_ads",
]
PERMISSIONS_BY_DESTINATION = {"LEAD_FORM": ["leads_retrieval"]}

# Example plan tiers that include ad campaign management; pass ads_entitled_tiers to ReadinessAgent to override.
# "internal" = the platform operator advertising its own services.
ADS_ENTITLED_TIERS = {"growth", "premium", "enterprise", "internal"}


@dataclass
class Rule:
    id: str
    severity: str                         # BLOCK | REVIEW | INFO
    patterns: list[str]
    message: str
    policy_url: str
    categories: set[str] | None = None    # None = all categories
    health_only: bool = False
    allow_if_claim_kinds: set[str] = field(default_factory=set)   # allowed when an approved claim of this kind covers it
    allow_if_confirmed_offer: bool = False   # allowed when a referenced OWNER_CONFIRMED offer's text contains the excerpt

    def compiled(self) -> list[re.Pattern]:
        return [re.compile(p, re.IGNORECASE) for p in self.patterns]


RULES: list[Rule] = [
    Rule("GUARANTEE", "BLOCK",
         [r"\bguarantee[sd]?\b", r"\bpakka\b", r"\bgaranti\b", r"\bassured (results?|returns?|success)\b",
          r"\b100\s?%\s?(results?|guarantee|success|safe|cure)\b", r"\brisk[- ]free\b"],
         "Guarantees of results are not allowed unless a written guarantee is on file.",
         URL_PROHIBITED_PRACTICES, allow_if_claim_kinds={"guarantee"}),
    Rule("GROWTH_MULTIPLIER", "BLOCK",
         [r"\b\d+(\.\d+)?\s?x\b", r"\b(double|triple)\s+(your|the)\b", r"\b\d+\s?%\s+(more|growth|increase|faster)\b"],
         "Unverified growth or result figures (e.g. '5X sales') are not allowed.",
         URL_PROHIBITED_PRACTICES),
    Rule("REVENUE_PROMISE", "BLOCK",
         [r"\b(increase|boost|grow|double|triple|multiply)\s+(your\s+)?(sales|revenue|profits?|income|turnover|roi)\b",
          r"\b(sales|revenue|profits?|income)\s+(will\s+)?(grow|double|increase)", r"\broi\b",
          r"\breturn on investment\b", r"\bdoubled (our|my|their) (sales|revenue|business|income)\b",
          r"\b(kamai|sales|revenue)\s+(badhao|badhaye|badhega|double)\b"],
         "Revenue, ROI or sales-growth promises are not allowed unless the owner verifies them in writing.",
         URL_PROHIBITED_PRACTICES, allow_if_claim_kinds={"case_study"}),
    Rule("TESTIMONIAL_OR_RATING", "BLOCK",
         [r"★", r"\b\d(\.\d)?\s?(stars?|/\s?5)\b", r"\brated\b", r"\b\d[\d,]*\+?\s+(happy|satisfied)\s+(customers|clients|students|patients)\b",
          r"\b(customers|clients|students|patients)\s+(say|love)\b", r"[\"“'‘][^\"”'’]{10,}[\"”'’]\s*[-–—]\s*\w+",
          r"\btrusted by\s+\d[\d,]*\+?", r"\b\d[\d,]*\+\s*(businesses|brands|clients|customers|shops)\b"],
         "Testimonials, ratings and customer counts need an owner-approved, consented record.",
         URL_PROHIBITED_PRACTICES, allow_if_claim_kinds={"testimonial", "rating"}),
    Rule("CERT_OR_PARTNER", "BLOCK",
         [r"\bcertified\b", r"\bcertificat", r"\baccredit", r"\bpartner\b", r"\baward", r"\biso\s?\d",
          r"\bhallmark", r"\bbis\b", r"\bapproved by\b", r"\bgovt\.? approved\b", r"\bofficial\b"],
         "Certification, partnership, award or hallmark claims need an owner-confirmed record.",
         URL_PROHIBITED_PRACTICES, allow_if_claim_kinds={"certification", "partnership"}),
    # Any "free" offer (free website, free demo, free consultation...) must be a specific, owner-confirmed offer
    # that the ad references, so its terms (what is free, for whom, until when) are on file. Not matched:
    # "X-free" compounds (hassle-free, toll-free), "free up", "feel free".
    Rule("FREE_OFFER", "BLOCK",
         [r"(?<![-\w])(?<!feel\s)free\b(?![-\s]+up\b)", r"\bmu+f[ae]?t\b", r"मु(?:फ़|फ)्त",
          r"\b(no|zero)[- ]cost\b", r"\bat no (extra )?(cost|charge)\b", r"\bcomplimentary\b",
          r"\bbina (kisi )?(paise|charge|kharch)"],
         "'Free' offers must match an owner-confirmed offer that this ad references (what is free, for whom, until when).",
         URL_PROHIBITED_PRACTICES, allow_if_confirmed_offer=True),
    Rule("SUPERLATIVE", "REVIEW",
         [r"\bbest\b", r"\bno\.?\s?1\b", r"#\s?1\b", r"\btop[- ]rated\b", r"\bcheapest\b", r"\blowest price\b",
          r"\bnumber one\b", r"\bsabse (accha|sasta|best)\b"],
         "Superlatives need substantiation; prefer a specific, true benefit.",
         URL_PROHIBITED_PRACTICES),
    Rule("SCARCITY_URGENCY", "REVIEW",
         [r"\bonly \d+ (left|seats|slots)\b", r"\blimited stock\b", r"\blast (day|chance)\b", r"\btoday only\b",
          r"\bhurry\b", r"\bselling fast\b"],
         "Stock or deadline claims must match a confirmed offer with dates.",
         URL_PROHIBITED_PRACTICES),
    Rule("HEALTH_OUTCOME", "BLOCK",
         [r"\bcure[sd]?\b", r"\bheal(s|ed|ing)?\b", r"\blose \d+\s?(kg|kilo|pounds|lbs)\b", r"\bweight[- ]loss\b",
          r"\bno side[- ]effects?\b", r"\bpainless\b", r"\bpermanent(ly)?\b", r"\btreat(s|ment)? (for )?(diabetes|bp|thyroid|pcod|back pain)\b",
          r"\breverse[sd]?\b"],
         "Health outcome or treatment claims are not allowed for this category.",
         URL_HEALTH, health_only=True),
    Rule("BEFORE_AFTER", "BLOCK",
         [r"\bbefore\s*(and|&|/)\s*after\b"],
         "Before/after framing is not allowed for health, wellness or beauty ads.",
         URL_HEALTH, categories={"clinic", "dentist", "yoga_wellness", "salon", "pharmacy"}),
    Rule("PERSONAL_ATTRIBUTES", "BLOCK",
         [r"\b(are you|do you have|you have|you're|you are|struggling with|suffering from|tired of being)\b[^.?!]{0,40}"
          r"\b(diabet\w*|depress\w*|anxious|anxiety|overweight|fat|obese|acne|bald\w*|debt|infertil\w*|lonely|pain|stress\w*)\b"],
         "Ads must not assert or imply a person's health, financial or other personal attributes.",
         URL_PERSONAL_ATTR),
    Rule("RX_DRUGS", "BLOCK",
         [r"\bprescription\b", r"\bantibiotic", r"\bsteroid", r"\bschedule h\b", r"\bwithout prescription\b"],
         "Do not promote prescription drugs; promote the store and its services.",
         URL_DRUGS, categories={"pharmacy", "clinic"}),
]

# Language that puts a campaign into Meta's Financial Products & Services special ad category.
FINANCIAL_PATTERNS = [r"\bemi\b", r"\bloan\b", r"\bcredit\b", r"\binsurance\b", r"\bgold (loan|scheme|savings)\b",
                      r"\binterest[- ]free\b", r"\bfinanc(e|ing)\b", r"\bsavings scheme\b", r"\binvest"]

# Audience descriptions must not target sensitive attributes.
SENSITIVE_TARGETING_PATTERNS = [r"\breligio", r"\bcaste\b", r"\bhindu\b", r"\bmuslim\b", r"\bchristian\b", r"\bsikh\b",
                                r"\bjain\b", r"\bpolitic", r"\bsexual orientation\b", r"\bgay\b", r"\blgbt",
                                r"\bdiabet", r"\bpregnan", r"\bdisab", r"\bmental health\b", r"\bdepress",
                                r"\bincome below\b", r"\bpoor\b", r"\bethnic"]

PRICE_PATTERN = re.compile(r"(?:₹|\brs\.?|\binr)\s?(\d(?:[\d,]*\d)?(?:\.\d{1,2})?)", re.IGNORECASE)
PERCENT_PATTERN = re.compile(r"\b(\d{1,3})\s?%")

# Advisory copy lengths (Meta's guidance on truncation; not a policy). Configurable.
COPY_LENGTH_HINTS = {"primary_text": 125, "headline": 40, "description": 30}
