"""Agent A — Campaign Readiness. Deterministic; no LLM.

READY             -> every required input exists and the Meta connection can run the campaign.
NEEDS_INFORMATION -> something the owner can supply is missing (budget, dates, photos, ...).
BLOCKED           -> something structural stops us (no consent, no Meta connection, demo data in live mode, ...).

mode="dry_run" downgrades connection/consent blockers to SIMULATED warnings so Demo Mode
can walk the whole flow. The same data in mode="live" is BLOCKED.
"""
from __future__ import annotations

from datetime import date, datetime, timezone

from . import policy_pack as pp
from .models import (CampaignBrief, ClientProfile, Destination, MetaConnection, ReadinessIssue,
                     ReadinessReport, ReadinessStatus)


class ReadinessAgent:
    def __init__(self, ads_entitled_tiers: set[str] | None = None):
        self.ads_entitled_tiers = {t.lower() for t in (ads_entitled_tiers or pp.ADS_ENTITLED_TIERS)}

    def check(self, profile: ClientProfile, conn: MetaConnection | None, brief: CampaignBrief,
              mode: str = "live") -> ReadinessReport:
        if mode not in ("live", "dry_run"):
            raise ValueError("mode must be 'live' or 'dry_run'")
        issues: list[ReadinessIssue] = []
        simulated = mode == "dry_run"

        def blocker(code, fld, msg, fix="", simulatable=True):
            if simulated and simulatable:
                issues.append(ReadinessIssue(code, "warning", fld, "SIMULATED: " + msg, fix))
            else:
                issues.append(ReadinessIssue(code, "blocker", fld, msg, fix))

        def missing(code, fld, msg, fix=""):
            issues.append(ReadinessIssue(code, "missing", fld, msg, fix))

        def warn(code, fld, msg, fix=""):
            issues.append(ReadinessIssue(code, "warning", fld, msg, fix))

        # ---- governance -------------------------------------------------------------------
        if profile.is_demo:
            blocker("DEMO_DATA", "is_demo", "This profile contains demo or simulation values. It can never run "
                    "as a live campaign.", "Use Demo Mode only.")
        if brief.simulation_only:
            blocker("SIMULATION_BRIEF", "brief.simulation_only",
                    "Budget, dates and targeting are simulation-only stand-ins, not owner-approved values.",
                    "The owner sets the real budget, dates and areas.")
        if not profile.intake_confirmed:
            missing("INTAKE_NOT_CONFIRMED", "intake_confirmed",
                    "Business Intake is a draft; the owner has not confirmed it.",
                    "Owner reviews and confirms every intake field.")
        if profile.plan_tier.lower() not in self.ads_entitled_tiers:
            blocker("ADS_NOT_IN_PLAN", "plan_tier",
                    f"Plan '{profile.plan_tier or 'none'}' does not include Ad Campaign Management.",
                    "Upgrade to a plan that includes ads.")
        c = profile.consents
        if not c.ads_module_approved:
            blocker("ADS_MODULE_NOT_APPROVED", "consents.ads_module_approved",
                    "The owner has not approved the Ads module.",
                    "Owner approves the Ads module.")
        if not c.content_ownership:
            blocker("NO_CONTENT_OWNERSHIP", "consents.content_ownership",
                    "The owner has not confirmed that the photos and text are theirs.",
                    "Owner confirms content ownership in Business Intake.")
        if not c.advertising_authorisation:
            blocker("NO_AD_AUTHORISATION", "consents.advertising_authorisation",
                    "No advertising authorisation recorded (create paused campaigns; spend only after go-live approval).",
                    "Owner accepts the advertising authorisation in Connect Meta.")

        # ---- meta connection -------------------------------------------------------------
        if conn is None or conn.token_status == "missing":
            blocker("NO_META_CONNECTION", "meta.token", "Meta is not connected.",
                    "Owner clicks Settings -> Connect Meta.")
        else:
            if conn.token_status in ("expired", "revoked"):
                blocker("META_TOKEN_" + conn.token_status.upper(), "meta.token",
                        f"Meta access is {conn.token_status}.", "Owner reconnects Meta.")
            if not conn.ad_account_id:
                blocker("NO_AD_ACCOUNT", "meta.ad_account_id", "No ad account was shared with this platform.",
                        "Reconnect Meta and select the ad account.")
            elif conn.ad_account_status not in (1, None):
                blocker("AD_ACCOUNT_NOT_ACTIVE", "meta.ad_account_status",
                        f"Ad account status is {conn.ad_account_status} (1 = active).",
                        "Owner resolves the account status in Meta Ads Manager.")
            elif conn.ad_account_status is None:
                warn("AD_ACCOUNT_STATUS_UNKNOWN", "meta.ad_account_status", "Ad account status not read yet.")
            if not conn.payment_method_on_file:
                blocker("NO_PAYMENT_METHOD", "meta.payment", "The ad account has no payment method.",
                        "Owner adds a payment method in Meta Billing.")
            if not conn.page_id:
                blocker("NO_FACEBOOK_PAGE", "meta.page_id", "No Facebook Page was shared. Ads run from a Page.",
                        "Create or connect the business's Facebook Page.")
            needed = list(pp.REQUIRED_PERMISSIONS)
            if brief.destination is not None:
                needed += pp.PERMISSIONS_BY_DESTINATION.get(str(brief.destination), [])
            lacking = [p for p in needed if p not in conn.granted_permissions]
            if lacking:
                blocker("MISSING_PERMISSIONS", "meta.granted_permissions",
                        "Missing Meta permissions: " + ", ".join(lacking), "Reconnect Meta and grant them.")
            if brief.destination == Destination.WHATSAPP and not conn.whatsapp_linked_to_page:
                blocker("WHATSAPP_NOT_LINKED", "meta.whatsapp",
                        "Click-to-WhatsApp needs the WhatsApp Business number linked to the Facebook Page.",
                        "Link WhatsApp in Page settings.")
            if not conn.instagram_user_id:
                warn("NO_INSTAGRAM", "meta.instagram_user_id",
                     "No Instagram account connected; ads will run on Facebook placements only.")
            if (conn.min_daily_budget_minor and brief.total_budget_minor and _days(brief)
                    and brief.total_budget_minor // _days(brief) < conn.min_daily_budget_minor):
                missing("BUDGET_BELOW_MINIMUM", "brief.total_budget_minor",
                        "Budget per day is below the ad account's minimum daily budget.",
                        "Raise the budget or shorten the campaign.")

        # ---- profile facts ---------------------------------------------------------------
        for fld, label in (("business_name", "Business name"), ("category", "Business category")):
            if not getattr(profile, fld):
                missing("PROFILE_" + fld.upper(), fld, f"{label} is missing from Business Intake.")
        if profile.business_name and profile.provenance_of("business_name") != "OWNER_CONFIRMED":
            warn("NAME_NOT_CONFIRMED", "business_name",
                 f"Business name '{profile.business_name}' is not owner-confirmed. "
                 + profile.notes.get("business_name", ""))
        if not profile.city:
            if profile.customers_visit:
                missing("PROFILE_CITY", "city", "City is missing from Business Intake.")
            else:
                warn("PROFILE_CITY", "city", "City not provided (online business): fine for national targeting, "
                     "but local targeting is impossible and GBP still needs it.")
        if not profile.phone and not profile.whatsapp:
            missing("NO_CONTACT", "phone", "Neither a primary phone nor a WhatsApp number is in Business Intake.")
        elif not profile.phone:
            warn("PROFILE_PHONE", "phone", "Primary phone not provided.")
        if not profile.languages:
            warn("LANGUAGES_NOT_PROVIDED", "languages", "Languages Supported is not provided; ad languages are unconfirmed.")
        pending = [c.id for c in list(profile.claims) + list(profile.offers) if c.provenance != "OWNER_CONFIRMED"]
        if pending:
            warn("CLAIMS_PENDING_APPROVAL", "claims",
                 f"{len(pending)} claim(s)/offer(s) await owner approval and cannot be used in ads: " + ", ".join(pending))
        if brief.destination == Destination.WHATSAPP:
            if not profile.whatsapp:
                missing("NO_WHATSAPP_NUMBER", "whatsapp", "WhatsApp destination chosen but no WhatsApp number.")
            elif profile.provenance_of("whatsapp") != "OWNER_CONFIRMED":
                missing("WHATSAPP_NOT_CONFIRMED", "whatsapp",
                        f"WhatsApp number {profile.whatsapp} is from a draft; availability and advertising use are "
                        "not confirmed.", "Owner confirms the number is live, staffed and may be advertised.")
        if brief.destination == Destination.WEBSITE and not profile.landing_page_verified:
            missing("LANDING_PAGE_NOT_VERIFIED", "website_url",
                    "Landing page has not been checked (renders correctly, loads fast, matches the ad). "
                    + profile.notes.get("website_url", ""))
        if profile.category and profile.category not in pp.CATEGORY_KEYS:
            missing("UNKNOWN_CATEGORY", "category", f"Category '{profile.category}' is not mapped for ads.")
        if not profile.services:
            missing("NO_SERVICES", "services", "No services or products listed in Business Intake.")
        if any(s.price_is_sample for s in profile.services):
            warn("SAMPLE_PRICES", "services", "Some prices are samples; ads will not mention prices.")
        if not profile.usable_assets():
            missing("NO_USABLE_ASSETS", "assets",
                    "No owner-confirmed photos or videos. Meta ads need an image or video.",
                    "Upload real business photos (storefront, team, products) and confirm ownership.")
        if profile.discovery_status != "approved":
            warn("DISCOVERY_DRAFT", "discovery_status", "AI Discovery is still a draft; angles are unconfirmed.")
        cat = pp.CATEGORY_KEYS.get(profile.category, {})
        if cat.get("regulated"):
            warn("REGULATED_CATEGORY", "category",
                 pp.REGULATED_REVIEW_NOTES.get(profile.category, "Regulated category: human review required."))

        # ---- brief -----------------------------------------------------------------------
        if not brief.goal:
            missing("NO_GOAL", "brief.goal", "Campaign goal not chosen.")
        elif brief.goal_provenance == "SIMULATION_ONLY":
            blocker("SIMULATED_GOAL", "brief.goal", f"Goal '{brief.goal}' is a simulation-only stand-in.",
                    "Owner confirms the real campaign objective.")
        elif brief.goal_provenance != "OWNER_CONFIRMED":
            missing("GOAL_NOT_CONFIRMED", "brief.goal",
                    f"Goal '{brief.goal}' is only recommended ({brief.goal_provenance}); the owner has not confirmed it.",
                    "Owner confirms the campaign objective.")
        if brief.destination is None:
            missing("NO_DESTINATION", "brief.destination", "Where should people go: WhatsApp, a form or the website?")
        if not brief.total_budget_minor:
            missing("NO_BUDGET", "brief.total_budget_minor", "Total budget not set by the owner.",
                    "The owner sets the budget; the system never assumes one.")
        if not brief.start_date or not brief.end_date:
            missing("NO_DATES", "brief.dates", "Start and end dates not set.")
        elif _days(brief) is None:
            missing("BAD_DATES", "brief.dates", "End date must be on or after the start date.")
        days = _days(brief)
        if (brief.max_daily_budget_minor and brief.total_budget_minor and days
                and brief.total_budget_minor / days > brief.max_daily_budget_minor):
            missing("ABOVE_DAILY_CAP", "brief.max_daily_budget_minor",
                    "Total budget spread over these dates exceeds the owner's daily cap.",
                    "Lengthen the campaign or lower the budget.")
        if not brief.geo:
            missing("NO_GEO", "brief.geo", "No target area chosen.",
                    "Use the confirmed address radius or service areas.")
        for g in brief.geo:
            if g.provenance == "SIMULATION_ONLY":
                blocker("SIMULATED_GEO", "brief.geo", f"Area '{g.label}' is a simulation-only stand-in.",
                        "Owner confirms the real service area.")
            elif g.provenance != "OWNER_CONFIRMED":
                missing("UNCONFIRMED_GEO", "brief.geo", f"Area '{g.label}' is a suggestion and is not confirmed.")
            if g.kind not in ("radius", "city", "country"):
                missing("BAD_GEO_KIND", "brief.geo", f"Unknown area type '{g.kind}'.")
            if g.kind == "country" and not g.country_code:
                missing("NO_COUNTRY_CODE", "brief.geo", f"'{g.label}' needs a country code.")
            if g.kind == "radius":
                if g.radius_km is None or not (1 <= g.radius_km <= 80):
                    missing("BAD_RADIUS", "brief.geo", f"Radius for '{g.label}' must be 1-80 km.")
                if g.latitude is None and not g.address:
                    missing("NO_GEO_CENTER", "brief.geo", f"'{g.label}' needs an address or coordinates.")
        if brief.destination == Destination.WEBSITE:
            if not brief.destination_url:
                missing("NO_DESTINATION_URL", "brief.destination_url", "Website destination chosen but no URL.")
            elif not brief.destination_url.startswith("https://"):
                missing("INSECURE_URL", "brief.destination_url", "Destination URL must start with https://.")
        if brief.featured_offer_id and brief.featured_offer_id not in {o.id for o in profile.offers}:
            missing("UNKNOWN_OFFER", "brief.featured_offer_id", "Featured offer is not in the confirmed offers.")
        for lang in brief.languages:
            if lang not in profile.languages and lang != "Hinglish":
                warn("LANGUAGE_NOT_IN_INTAKE", "brief.languages",
                     f"{lang} is not listed in Languages Supported; replies may not be possible in it.")

        if any(i.severity == "blocker" for i in issues):
            status = ReadinessStatus.BLOCKED
        elif any(i.severity == "missing" for i in issues):
            status = ReadinessStatus.NEEDS_INFORMATION
        else:
            status = ReadinessStatus.READY
        return ReadinessReport(status=status, mode=mode, issues=issues,
                               checked_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))


def _days(brief: CampaignBrief) -> int | None:
    try:
        d = (date.fromisoformat(brief.end_date) - date.fromisoformat(brief.start_date)).days + 1
    except (ValueError, TypeError):
        return None
    return d if d >= 1 else None
