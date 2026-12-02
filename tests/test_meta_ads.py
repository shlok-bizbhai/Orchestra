"""Safety-critical behaviour of the Meta Ads module, on fictional data. Run: python -m unittest discover -s tests -t .

Fixtures:
  draft_profile()    the fictional business exactly as its unconfirmed intake draft gives it (gaps and all)
  simulated()        the same profile with the labelled Demo Mode overlay (dry-run only)
  confirmed_client() TEST FIXTURE ONLY: a hypothetical future state where an owner has confirmed the intake, the
                     low-risk USPs, consents, a budget/area and photos. Used to test the live path end to end
                     against the simulated Meta API. No real owner has confirmed anything.
"""
from __future__ import annotations

import contextlib
import copy
import io
import json
import re
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from bizbhai_orchestration.demo import run_demo
from bizbhai_orchestration.demo.run_demo import (ConfigError, NetworkGuard, apply_simulation, demo_llm,
                                                 simulate_insights, validate_config)
from bizbhai_orchestration.meta_ads.analytics import AnalyticsAgent, metrics_from_row
from bizbhai_orchestration.meta_ads.approvals import ApprovalRequired, ApprovalStore
from bizbhai_orchestration.meta_ads.audit import AuditLog
from bizbhai_orchestration.meta_ads.compliance import ComplianceAgent
from bizbhai_orchestration.meta_ads.execution import ExecutionAgent, ExecutionError, GoLiveBlocked
from bizbhai_orchestration.meta_ads.llm import FakeLLM, check_narrative_numbers, check_narrative_promises
from bizbhai_orchestration.meta_ads.meta_client import (AssetGuard, AssetNotAllowed, FakeMetaTransport, HttpResponse,
                                                        InvalidRequestError, MetaGraphClient, RateLimitedError,
                                                        TokenInvalidError)
from bizbhai_orchestration.meta_ads.models import (KPI, AdSetPlan, Asset, CampaignStrategy, Claim, CreativeVariant,
                                                   Provenance, ReadinessStatus, Recommendation)
from bizbhai_orchestration.meta_ads.optimization import OptimizationAgent
from bizbhai_orchestration.meta_ads.orchestrator import MetaAdsOrchestrator
from bizbhai_orchestration.meta_ads.profile_loader import load_brief, load_connection, load_profile
from bizbhai_orchestration.meta_ads.readiness import ReadinessAgent
from bizbhai_orchestration.meta_ads.secrets import InMemorySecretStore, meta_token_secret_name

ROOT = Path(__file__).parents[1]
DATA_FILE = run_demo.DEFAULT_CONFIG
DATA = json.loads(DATA_FILE.read_text(encoding="utf-8"))
SIM = DATA["simulation_only"]
CANNED = DATA["canned_ai"]
TODAY = date(2026, 11, 6)
LOW_RISK_USPS = SIM["simulated_owner_confirmations"]["claims"]


def draft_profile():
    return load_profile(DATA["profile"])


def simulated():
    return apply_simulation(draft_profile(), SIM), load_connection(SIM["connection"]), load_brief(SIM["brief"])


def confirmed_client():
    """TEST FIXTURE ONLY - hypothetical fully confirmed record (see module docstring)."""
    p = apply_simulation(draft_profile(), SIM)
    p.is_demo = False
    p.assets = [Asset("img_owner_photo_1", "image", "uploads/team.jpg", "Team photo (test fixture)", True, "client_upload"),
                Asset("img_owner_photo_2", "image", "uploads/office.jpg", "Workspace (test fixture)", True, "client_upload"),
                Asset("img_unlicensed_lobby", "image", "x", "Unlicensed photo (test fixture)", False, "website_scrape")]
    b = copy.deepcopy(SIM["brief"])
    b.update(simulation_only=False, goal_provenance="OWNER_CONFIRMED")
    b["geo"] = [{"kind": "country", "label": "India", "country_code": "IN", "provenance": "OWNER_CONFIRMED"}]
    return p, load_connection(SIM["connection"]), load_brief(b)


def fixture_llm():
    """Canned responses, with asset IDs mapped to the confirmed-client fixture's photos."""
    base = demo_llm(CANNED)
    mapping = {"sim_img_desk_plant": "img_owner_photo_1", "sim_img_brand_card": "img_owner_photo_2"}
    creative = base.responders["creative"]

    def remapped(prompt):
        out = creative(prompt)
        for v in out["variants"]:
            v["asset_ids"] = [mapping.get(a, a) for a in v["asset_ids"]]
        return out
    return FakeLLM({**base.responders, "creative": remapped})


def build(fixture=confirmed_client, llm=None):
    profile, conn, brief = fixture()
    audit = AuditLog()
    approvals = ApprovalStore(audit)
    llm = llm or (fixture_llm() if fixture is confirmed_client else demo_llm(CANNED))
    orch = MetaAdsOrchestrator(llm=llm, approvals=approvals, audit=audit,
                               compliance=ComplianceAgent(llm=llm, today=TODAY))
    fake = FakeMetaTransport()
    secrets = InMemorySecretStore({meta_token_secret_name(profile.tenant_id): "tok-SECRET", "meta/app_secret": "s"})
    client = MetaGraphClient(profile.tenant_id, secrets, AssetGuard(profile.tenant_id, conn.allowed_ids()),
                             transport=fake, audit=audit, sleep=lambda s: None)
    ex = ExecutionAgent(client, approvals, audit)
    return profile, conn, brief, audit, approvals, orch, fake, client, ex


def approve_all(approvals, reqs):
    for r in reqs:
        role = "compliance_reviewer" if r.kind == "COMPLIANCE_REVIEW" else "owner"
        approvals.decide(r.id, approver="t", role=role, approve=True)


def codes(report, severity=None):
    return {i.code for i in report.issues if severity is None or i.severity == severity}


# ======================================================================================== data hygiene

class DemoDataTests(unittest.TestCase):
    def test_no_private_data_in_shareable_files(self):
        """Every file meant for the repository: no product brand, Indian phone numbers, local paths or credentials."""
        patterns = {
            # The Python package name is the only allowed use of the brand. Split so this file does not match itself.
            "brand": re.compile("biz" + r"bhai(?!_orchestration\b)", re.IGNORECASE),
            "indian phone": re.compile(r"\+91[\s-]?\d|(?<![\d.])[6-9]\d{4}[\s-]?\d{5}(?!\d)"),
            "local path": re.compile(r"\b[A-Za-z]:\\+\w|/(?:home|Users)/\w"),
            "credential": re.compile(r"\bEAA[A-Za-z0-9]{20,}|\bsk-ant-\w{8,}|\bAKIA[0-9A-Z]{16}|BEGIN [A-Z ]*PRIVATE KEY"),
        }
        files = [DATA_FILE, ROOT / "README.md", ROOT / "requirements-optional.txt", ROOT / "docs/architecture.md"]
        files += sorted((ROOT / "bizbhai_orchestration").rglob("*.py")) + sorted((ROOT / "tests").glob("*.py"))
        for f in files:
            # Meta's rate-limit error code range has the shape of a phone number; exempt that exact text only.
            text = f.read_text(encoding="utf-8").replace("80000" + "-80014", "")
            for label, rx in patterns.items():
                m = rx.search(text)
                self.assertIsNone(m, f"{f.name}: {label}: {m}")

    def test_sample_config_is_unmistakably_fictional(self):
        self.assertIs(DATA["fictional"], True)
        self.assertTrue(DATA["_about"].startswith("FICTIONAL"))
        self.assertIn("Fictional", DATA["profile"]["business_name"]["value"])
        self.assertRegex(DATA["profile"]["whatsapp"]["value"], r"^\+1 \d{3}-555-01\d\d$")     # reserved for fiction
        hosts = re.findall(r"https?://([^/\s\"]+)", json.dumps(DATA))
        self.assertTrue(hosts)
        self.assertTrue(all(h.endswith(".example") for h in hosts), hosts)                     # reserved TLD

    def test_missing_fields_stay_missing(self):
        p = draft_profile()
        for f in ("city", "state", "address", "phone", "booking_url"):
            self.assertFalse(getattr(p, f), f)
            self.assertEqual(p.provenance_of(f), "NOT_PROVIDED", f)
        self.assertEqual(p.assets, [])
        self.assertEqual(p.goals, [])
        self.assertEqual(p.languages, [])
        self.assertIsNone(DATA["profile"].get("connection"))
        self.assertFalse(any(c.provenance == Provenance.OWNER_CONFIRMED for c in p.claims + p.offers))
        self.assertEqual(p.whatsapp, DATA["profile"]["whatsapp"]["value"])
        self.assertEqual(p.provenance_of("whatsapp"), "SOURCE_DOCUMENT_DRAFT")

    def test_simulation_values_are_labelled(self):
        self.assertTrue(SIM["brief"]["simulation_only"])
        self.assertTrue(all(g["provenance"] == "SIMULATION_ONLY" for g in SIM["brief"]["geo"]))
        self.assertTrue(all(a["source"] != "client_upload" for a in SIM["assets"]))


# ======================================================================================== demo configuration

class DemoConfigTests(unittest.TestCase):
    def run_main(self, data, *extra):
        with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(io.StringIO()) as out, \
                contextlib.redirect_stderr(io.StringIO()) as err:
            cfg = Path(d) / "custom.json"
            cfg.write_text(json.dumps(data), encoding="utf-8")
            rc = run_demo.main(["--config", str(cfg), "--out", str(Path(d) / "out"), *extra])
            produced = (Path(d) / "out").exists()
        return rc, out.getvalue(), err.getvalue(), produced

    def test_config_option_loads_another_business(self):
        data = copy.deepcopy(DATA)
        data["profile"]["business_name"]["value"] = "Second Invented Business (Fictional)"
        data["profile"]["tenant_id"] = SIM["connection"]["tenant_id"] + "-2"
        data["simulation_only"]["connection"]["tenant_id"] = data["profile"]["tenant_id"]
        data["simulation_only"]["brief"].update(total_budget_minor=600000, start_date="2027-01-04", end_date="2027-01-06")
        rc, out, _, _ = self.run_main(data)
        self.assertEqual(rc, 0, out)
        self.assertIn("Second Invented Business", out)
        self.assertIn("day 3 of 3", out)
        self.assertIn("Real Meta network calls attempted: 0", out)

    def test_non_simulation_configs_refused(self):
        def change(path, value):
            d = copy.deepcopy(DATA)
            node = d["simulation_only"]
            for k in path[:-1]:
                node = node[k]
            node[path[-1]] = value
            return d
        for path, value in ((("brief", "simulation_only"), False), (("brief", "simulation_only"), "true"),
                            (("brief", "goal_provenance"), "OWNER_CONFIRMED"),
                            (("brief", "geo", 0, "provenance"), "OWNER_CONFIRMED"),
                            (("connection", "ad_account_id"), "act_1234567890"),
                            (("connection", "page_id"), "1234567890"),
                            (("connection", "tenant_id"), "SOMEONE-ELSE"),
                            (("assets", 0, "path"), "uploads/photo.jpg")):
            with self.subTest(path=path, value=value):
                rc, _, err, produced = self.run_main(change(path, value))
                self.assertEqual(rc, 2)
                self.assertIn("Configuration refused", err)
                self.assertFalse(produced)                      # refused before anything ran

    def test_credentials_in_config_refused(self):
        for extra in ({"access_token": "x"}, {"note": "EAA" + "b" * 30}, {"nested": [{"API_KEY": "x"}]},
                      {"note": "sk-" + "ant-" + "c" * 20}):
            with self.subTest(extra=list(extra)), self.assertRaises(ConfigError):
                validate_config({**DATA, **extra})

    def test_missing_canned_text_refused(self):
        data = copy.deepcopy(DATA)
        del data["canned_ai"]["creative"]
        rc, _, err, _ = self.run_main(data)
        self.assertEqual(rc, 2)
        self.assertIn("creative", err)

    def test_missing_config_file_refused(self):
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(run_demo.main(["--config", "no-such-file.json"]), 2)
        self.assertIn("cannot read", err.getvalue())


# ======================================================================================== readiness

class ReadinessTests(unittest.TestCase):
    def test_unconfirmed_draft_reports_what_is_missing(self):
        brief = load_brief({"goal": "more_leads", "goal_provenance": "AI_GENERATED", "destination": "WHATSAPP"})
        rep = ReadinessAgent().check(draft_profile(), None, brief, mode="live")
        self.assertEqual(rep.status, ReadinessStatus.BLOCKED)
        self.assertTrue({"NO_META_CONNECTION", "NO_CONTENT_OWNERSHIP", "NO_AD_AUTHORISATION",
                         "ADS_MODULE_NOT_APPROVED"} <= codes(rep, "blocker"))
        self.assertTrue({"INTAKE_NOT_CONFIRMED", "WHATSAPP_NOT_CONFIRMED", "NO_USABLE_ASSETS", "NO_BUDGET",
                         "NO_DATES", "NO_GEO", "GOAL_NOT_CONFIRMED"} <= codes(rep, "missing"))
        self.assertTrue({"NAME_NOT_CONFIRMED", "PROFILE_CITY", "LANGUAGES_NOT_PROVIDED",
                         "CLAIMS_PENDING_APPROVAL"} <= codes(rep, "warning"))

    def test_missing_advertising_account_connection_blocks(self):
        p, _, b = confirmed_client()
        rep = ReadinessAgent().check(p, None, b, mode="live")
        self.assertEqual(rep.status, ReadinessStatus.BLOCKED)
        self.assertIn("NO_META_CONNECTION", codes(rep, "blocker"))

    def test_website_destination_needs_verified_landing_page(self):
        p, c, b = confirmed_client()
        b.destination, b.goal, b.destination_url = b.destination.__class__("WEBSITE"), "website_visits", p.website_url
        self.assertIn("LANDING_PAGE_NOT_VERIFIED", codes(ReadinessAgent().check(p, c, b, "live"), "missing"))

    def test_simulation_overlay_is_blocked_in_live_mode(self):
        p, c, b = simulated()
        rep = ReadinessAgent().check(p, c, b, mode="live")
        self.assertEqual(rep.status, ReadinessStatus.BLOCKED)
        self.assertTrue({"DEMO_DATA", "SIMULATION_BRIEF", "SIMULATED_GEO", "SIMULATED_GOAL"} <= codes(rep, "blocker"))
        self.assertEqual(ReadinessAgent().check(p, c, b, mode="dry_run").status, ReadinessStatus.READY)

    def test_confirmed_client_is_ready(self):
        p, c, b = confirmed_client()
        self.assertEqual(ReadinessAgent().check(p, c, b, "live").status, ReadinessStatus.READY)

    def test_missing_budget_needs_information(self):
        p, c, b = confirmed_client()
        b.total_budget_minor = None
        rep = ReadinessAgent().check(p, c, b, "live")
        self.assertEqual(rep.status, ReadinessStatus.NEEDS_INFORMATION)
        self.assertIn("NO_BUDGET", codes(rep))

    def test_missing_permission_and_whatsapp_link_block(self):
        p, c, b = confirmed_client()
        c.granted_permissions.remove("pages_manage_ads")
        c.whatsapp_linked_to_page = False
        self.assertTrue({"MISSING_PERMISSIONS", "WHATSAPP_NOT_LINKED"} <= codes(ReadinessAgent().check(p, c, b, "live")))

    def test_daily_cap_exceeded(self):
        p, c, b = confirmed_client()
        b.max_daily_budget_minor = 100000
        self.assertIn("ABOVE_DAILY_CAP", codes(ReadinessAgent().check(p, c, b, "live")))


# ======================================================================================== strategy

class StrategyTests(unittest.TestCase):
    def setUp(self):
        self.profile, self.conn, self.brief, _, _, self.orch, *_ = build()

    def test_campaign_plan(self):
        s = self.orch.strategy.propose(self.profile, self.brief, self.conn)
        self.assertEqual((s.objective, s.optimization_goal, s.destination_type),
                         ("OUTCOME_LEADS", "CONVERSATIONS", "WHATSAPP"))
        self.assertEqual(len(s.ad_sets), 1)
        self.assertEqual(s.ad_sets[0].geo[0].country_code, "IN")
        self.assertEqual(sum(a.lifetime_budget_minor for a in s.ad_sets), self.brief.total_budget_minor)
        self.assertEqual(s.kpis[0].name, "conversations_started")
        self.assertTrue(any("guaranteed" in r for r in s.risks))

    def test_b2b_audience(self):
        s = self.orch.strategy.propose(self.profile, self.brief, self.conn)
        self.assertIn("business owners", s.ad_sets[0].audience_description.lower())
        self.assertGreaterEqual(s.ad_sets[0].age_min, 18)
        # Without Claude's description, the B2B fallback still describes business owners, not consumers.
        quiet = FakeLLM({"strategy": lambda _p: {"rationale": "", "audience_descriptions": [], "creative_angles": [],
                                                  "assumptions_to_confirm": [], "risks": []}})
        from bizbhai_orchestration.meta_ads.strategy import StrategyAgent
        s2 = StrategyAgent(quiet).propose(self.profile, self.brief, self.conn)
        self.assertIn("business owners", s2.ad_sets[0].audience_description.lower())
        # The B2B audience text passes the sensitive-targeting check.
        rep = ComplianceAgent(today=TODAY).review(self.profile, self.brief, s, [])
        self.assertNotIn("SENSITIVE_TARGETING", {f.rule_id for f in rep.findings})

    def test_prompts_mark_unapproved_claims(self):
        llm = fixture_llm()
        build(llm=llm)[5].prepare_plan(*confirmed_client(), mode="live")
        prompt = next(c["prompt"] for c in llm.calls if c["task"] == "creative")
        material = json.loads(prompt.split("Material:\n", 1)[1])
        self.assertNotIn("Set up in 10 days", [c["text"] for c in material["confirmed_claims"]])
        self.assertIn("Set up in 10 days", material["NOT_approved_never_state"])
        self.assertTrue(all(s["price"] is None for s in material["services"]))   # prices unconfirmed


# ======================================================================================== compliance

class ComplianceTests(unittest.TestCase):
    def setUp(self):
        self.profile, _, self.brief = confirmed_client()
        self.strategy = CampaignStrategy("OUTCOME_LEADS", "CONVERSATIONS", "WHATSAPP", "IMPRESSIONS",
                                         "LOWEST_COST_WITHOUT_CAP", [],
                                         [AdSetPlan("as1", "x", "Small business owners in India, 18+", [])],
                                         15, 3000000, [KPI("conversations_started", "", "measured")], "", [], [], [])

    def review(self, text, claims=("usp_full_service",), assets=("img_owner_photo_1",), audience=None, category=None):
        if audience:
            self.strategy.ad_sets[0].audience_description = audience
        if category:
            self.profile.category = category
        v = CreativeVariant("v1", "English", "a", text, "Headline", "Desc", "WHATSAPP_MESSAGE", "", list(assets), list(claims))
        return ComplianceAgent(today=TODAY).review(self.profile, self.brief, self.strategy, [v])

    def blocks(self, rep):
        return {f.rule_id for f in rep.findings if f.severity == "BLOCK"}

    def test_clean_copy_passes(self):
        rep = self.review("Fernhollow arranges plants, pots and care for your office together. "
                          "Message us on WhatsApp.")
        self.assertTrue(rep.passed, rep.findings)

    def test_unverified_5x_blocked(self):
        b = self.blocks(self.review("Work 5X faster with Fernhollow"))
        self.assertTrue({"GROWTH_MULTIPLIER", "UNAPPROVED_CLAIM"} <= b)
        self.assertIn("UNAPPROVED_CLAIM", self.blocks(self.review("Join the plant plan", claims=("claim_5x_productivity",))))

    def test_guarantee_blocked(self):
        self.assertIn("GUARANTEE", self.blocks(self.review("Guaranteed results for your office")))

    def test_unverified_testimonials_blocked(self):
        self.assertIn("TESTIMONIAL_OR_RATING",
                      self.blocks(self.review("'Fernhollow changed how our office feels' - a happy manager")))
        self.assertIn("TESTIMONIAL_OR_RATING", self.blocks(self.review("Trusted by 500+ businesses")))
        self.assertIn("UNAPPROVED_CLAIM", self.blocks(self.review("Hear from our clients", claims=("claim_testimonials",))))

    def test_approved_testimonial_allowed(self):
        self.profile.claims.append(Claim("rating_ok", "Rated 4.8 by our clients", kind="rating",
                                         evidence="Owner-verified, consented (test fixture)"))
        self.assertNotIn("TESTIMONIAL_OR_RATING", self.blocks(self.review("Rated 4.8 by our clients", claims=("rating_ok",))))

    def test_unconfirmed_prices_blocked(self):
        self.assertIn("UNCONFIRMED_PRICE", self.blocks(self.review("Starter at Rs 1,200 a month")))
        self.assertIn("UNCONFIRMED_PRICE", self.blocks(self.review("Setup from ₹2,500")))
        self.assertIn("UNVERIFIED_PRICE", self.blocks(self.review("Plans from Rs 999")))

    def test_price_allowed_once_owner_confirms(self):
        starter = next(s for s in self.profile.services if s.name == "Fernhollow Starter")
        starter.price_provenance = Provenance.OWNER_CONFIRMED
        self.assertNotIn("UNCONFIRMED_PRICE", self.blocks(self.review("Starter at Rs 1,200 a month")))

    def test_unapproved_marketing_claims_blocked(self):
        self.assertIn("UNAPPROVED_CLAIM", self.blocks(self.review("Your office is ready in 10 days")))
        self.assertIn("UNAPPROVED_CLAIM", self.blocks(self.review("Book a free plant survey today")))
        self.assertIn("UNAPPROVED_CLAIM", self.blocks(self.review("Go live soon", claims=("offer_free_plant_survey",))))
        self.assertIn("REVENUE_PROMISE", self.blocks(self.review("Boost your sales with plants")))
        self.assertIn("REVENUE_PROMISE", self.blocks(self.review("See real ROI in weeks")))
        self.assertIn("THIRD_PARTY_NAME", self.blocks(self.review("Works with PotPilot Example and GardenGrid Example")))
        self.assertIn("CERT_OR_PARTNER", self.blocks(self.review("Official Meta partner agency")))

    def test_unverified_service_claims_blocked(self):
        for text in ("Support 24/7 for your office", "100% automated watering", "Instant replacement plants",
                     "Never miss a watering again", "Hamari team din-raat available hai"):
            self.assertIn("UNAPPROVED_CLAIM", self.blocks(self.review(text)), text)

    def test_free_offer_needs_confirmed_offer(self):
        for text in ("Get a free plant for your desk", "Free demo on WhatsApp", "Pehla plant bilkul muft",
                     "Setup at no extra cost", "A complimentary consultation"):
            self.assertIn("FREE_OFFER", self.blocks(self.review(text)), text)
        for text in ("Hassle-free setup", "Feel free to message us", "Free up your time for work"):
            self.assertNotIn("FREE_OFFER", self.blocks(self.review(text)), text)
        # A free offer the ad references, once the owner confirms it, is allowed.
        self.profile.offers[0].provenance = Provenance.OWNER_CONFIRMED          # offer_free_plant_survey
        rep = self.review("Book a free plant survey", claims=("usp_full_service", "offer_free_plant_survey"))
        self.assertFalse({"FREE_OFFER", "UNAPPROVED_CLAIM"} & self.blocks(rep))
        # ...but not if the ad states it without referencing the offer.
        self.assertIn("FREE_OFFER", self.blocks(self.review("Book a free plant survey")))

    def test_draft_claim_not_usable_until_confirmed(self):
        p = draft_profile()                       # unconfirmed draft: USPs are still SOURCE_DOCUMENT_DRAFT
        v = CreativeVariant("v1", "English", "a", "No gardening skills needed.", "H", "D", "WHATSAPP_MESSAGE", "", [],
                            ["usp_no_gardening"])
        rep = ComplianceAgent(today=TODAY).review(p, self.brief, self.strategy, [v])
        self.assertIn("UNAPPROVED_CLAIM", {f.rule_id for f in rep.findings if f.severity == "BLOCK"})

    def test_unauthorised_images_blocked(self):
        self.assertIn("ASSET_RIGHTS", self.blocks(self.review("Plants, pots, care.", assets=("img_unlicensed_lobby",))))
        self.assertIn("UNKNOWN_ASSET", self.blocks(self.review("Plants, pots, care.", assets=("not_uploaded",))))
        self.assertIn("NO_ASSET", self.blocks(self.review("Plants, pots, care.", assets=())))
        # Simulation placeholders are only acceptable on demo profiles, never on a live client.
        self.profile.assets.append(Asset("sim_img", "image", "simulation://x", "", True, "simulation_placeholder"))
        self.assertIn("ASSET_RIGHTS", self.blocks(self.review("Plants, pots, care.", assets=("sim_img",))))

    def test_competitor_mention_blocked(self):
        self.assertIn("COMPETITOR_MENTION", self.blocks(self.review("Cheaper than Mossbarrow Example")))

    def test_unknown_claim_blocked(self):
        self.assertIn("UNKNOWN_CLAIM", self.blocks(self.review("Plants, pots, care.", claims=("made_up",))))

    def test_personal_attributes_blocked(self):
        self.assertIn("PERSONAL_ATTRIBUTES", self.blocks(self.review("Are you in debt because of slow sales?")))

    def test_financial_language_sets_special_category(self):
        rep = self.review("Easy EMI on every Fernhollow plan")
        self.assertEqual(rep.special_ad_categories, ["FINANCIAL_PRODUCTS_SERVICES"])
        self.assertTrue(rep.needs_human_review)

    def test_sensitive_targeting_blocks_plan(self):
        rep = self.review("Plants, pots, care.", audience="Hindu shop owners in India")
        self.assertFalse(rep.passed)
        self.assertIn("SENSITIVE_TARGETING", self.blocks(rep))

    def test_regulated_category_needs_review(self):
        self.assertTrue(self.review("Plants, pots, care.", category="dentist").needs_human_review)

    def test_stale_policy_pack_fails_closed(self):
        v = CreativeVariant("v1", "English", "a", "Plants, pots, care.", "H", "D", "WHATSAPP_MESSAGE", "",
                            ["img_owner_photo_1"], ["usp_full_service"])
        rep = ComplianceAgent(today=TODAY + timedelta(days=60)).review(self.profile, self.brief, self.strategy, [v])
        self.assertFalse(rep.passed)


# ======================================================================================== execution

class ExecutionTests(unittest.TestCase):
    def setUp(self):
        (self.profile, self.conn, self.brief, self.audit, self.approvals, self.orch, self.fake,
         self.client, self.ex) = build()
        res = self.orch.prepare_plan(self.profile, self.conn, self.brief, mode="live", variants_per_language=2)
        self.assertEqual(res.state, "AWAITING_PLAN_APPROVAL")
        self.plan, self.reqs = res.plan, res.approvals
        self.assets = {a.id: a for a in self.profile.assets}

    def create(self):
        return self.orch.execute(self.ex, self.plan, self.conn, lambda a: b"img", self.assets)

    def test_plan_blocks_unapproved_variants(self):
        self.assertEqual(self.plan.compliance.approved_variant_ids, ["v1", "v2", "v3", "v4"])
        self.assertEqual(self.plan.compliance.blocked_variant_ids, ["v5", "v6", "v7"])

    def test_no_meta_writes_without_owner_approval(self):
        with self.assertRaises(ApprovalRequired):
            self.create()
        self.assertEqual(self.fake.requests, [])

    def test_owner_approval_alone_insufficient_when_review_flagged(self):
        owner_req = next(r for r in self.reqs if r.kind == "PLAN")
        self.approvals.decide(owner_req.id, approver="o", role="owner", approve=True)
        with self.assertRaises(ApprovalRequired):
            self.create()

    def test_owner_cannot_sign_compliance_review(self):
        rev = next(r for r in self.reqs if r.kind == "COMPLIANCE_REVIEW")
        with self.assertRaises(PermissionError):
            self.approvals.decide(rev.id, approver="o", role="owner", approve=True)

    def test_rejected_plan_cannot_execute(self):
        for r in self.reqs:
            role = "compliance_reviewer" if r.kind == "COMPLIANCE_REVIEW" else "owner"
            self.approvals.decide(r.id, approver="t", role=role, approve=r.kind != "PLAN")
        with self.assertRaises(ApprovalRequired):
            self.create()

    def test_everything_created_paused_with_validate_first(self):
        approve_all(self.approvals, self.reqs)
        dep, _ = self.create()
        creates = [r for r in self.fake.requests if r["method"] == "POST" and r["path"].split("/")[-1] in
                   ("campaigns", "adsets", "ads")]
        real = [r for r in creates if "execution_options" not in r["params"]]
        dry = [r for r in creates if "execution_options" in r["params"]]
        self.assertTrue(real)
        self.assertEqual({r["params"]["status"] for r in real}, {"PAUSED"})
        self.assertEqual(len(dry), len(real))
        self.assertEqual(dep.lifetime_budget_total_minor, self.brief.total_budget_minor)
        adset = next(r for r in real if r["path"].endswith("/adsets"))
        self.assertEqual(adset["params"]["targeting"]["geo_locations"], {"countries": ["IN"]})

    def test_simulation_plan_refused_on_real_meta_transport(self):
        p, c, b = simulated()
        _, _, _, audit, approvals, orch, _, _, _ = build(fixture=simulated)
        res = orch.prepare_plan(p, c, b, mode="dry_run", variants_per_language=2)
        approve_all(approvals, res.approvals)
        secrets = InMemorySecretStore({meta_token_secret_name(p.tenant_id): "tok"})
        real = MetaGraphClient(p.tenant_id, secrets, AssetGuard(p.tenant_id, c.allowed_ids()), audit=audit)
        with NetworkGuard() as net:
            with self.assertRaises(ExecutionError):
                ExecutionAgent(real, approvals, audit).create_paused(res.plan, c, lambda a: b"", {a.id: a for a in p.assets})
        self.assertEqual(net.attempts, 0)

    def test_plan_edit_after_approval_invalidates_it(self):
        approve_all(self.approvals, self.reqs)
        self.plan.strategy.ad_sets[0].lifetime_budget_minor += 100000
        with self.assertRaises(ApprovalRequired):
            self.create()

    def test_rerun_is_idempotent(self):
        approve_all(self.approvals, self.reqs)
        dep1, _ = self.create()
        n = len([r for r in self.fake.requests if r["method"] == "POST"])
        dep2, _ = self.create()
        self.assertEqual(dep1.ad_ids, dep2.ad_ids)
        self.assertEqual(n, len([r for r in self.fake.requests if r["method"] == "POST"]))

    def test_crash_recovery_finds_existing_objects_by_tag(self):
        approve_all(self.approvals, self.reqs)
        dep1, _ = self.create()
        self.ex.ledger.clear()   # simulate losing the ledger after Meta created the objects
        dep2, _ = self.create()
        self.assertEqual(dep1.campaign_id, dep2.campaign_id)
        self.assertEqual(dep1.ad_ids, dep2.ad_ids)

    def test_go_live_requires_matching_approval_and_cap(self):
        approve_all(self.approvals, self.reqs)
        dep, golive = self.create()
        with self.assertRaises(ApprovalRequired):
            self.ex.go_live(dep)
        self.approvals.decide(golive.id, approver="o", role="owner", approve=True, max_spend_minor=1000)
        with self.assertRaises(ApprovalRequired):      # cap below lifetime budget
            self.ex.go_live(dep)
        self.assertNotEqual(self.fake.objects[dep.campaign_id]["status"], "ACTIVE")

    def test_go_live_blocked_if_meta_disapproved(self):
        approve_all(self.approvals, self.reqs)
        dep, golive = self.create()
        self.approvals.decide(golive.id, approver="o", role="owner", approve=True,
                              max_spend_minor=dep.lifetime_budget_total_minor)
        self.fake.review[next(iter(dep.ad_ids.values()))] = "DISAPPROVED"
        with self.assertRaises(GoLiveBlocked):
            self.ex.go_live(dep)
        self.assertNotEqual(self.fake.objects[dep.campaign_id]["status"], "ACTIVE")

    def test_go_live_activates_campaign_last(self):
        approve_all(self.approvals, self.reqs)
        dep, golive = self.create()
        self.approvals.decide(golive.id, approver="o", role="owner", approve=True,
                              max_spend_minor=dep.lifetime_budget_total_minor)
        self.ex.go_live(dep)
        activations = [r["path"] for r in self.fake.requests if r["params"].get("status") == "ACTIVE"]
        self.assertEqual(activations[-1], dep.campaign_id)

    def test_go_live_approval_expires(self):
        approve_all(self.approvals, self.reqs)
        dep, golive = self.create()
        self.approvals.decide(golive.id, approver="o", role="owner", approve=True,
                              max_spend_minor=dep.lifetime_budget_total_minor)
        later = datetime.now(timezone.utc) + timedelta(days=8)
        self.approvals.now = lambda: later
        with self.assertRaises(ApprovalRequired):
            self.ex.go_live(dep)

    def test_refuses_active_create(self):
        with self.assertRaises(ExecutionError):
            self.ex._create("act_SIM0001", "campaigns", {"name": "x", "status": "ACTIVE"}, "f" * 64, "c")

    def test_budget_shift_cannot_raise_total(self):
        approve_all(self.approvals, self.reqs)
        dep, _ = self.create()
        rec = Recommendation("r", "BUDGET_REALLOCATION", "adset", "as1", "", {},
                             {"action": "shift_budget", "lifetime_budgets_minor": {"as1": dep.lifetime_budget_total_minor + 1}})
        self.approvals.decide(self.approvals.request(dep.tenant_id, "OPTIMIZATION", rec.change_hash(), "x").id,
                              approver="o", role="owner", approve=True)
        with self.assertRaises(ExecutionError):
            self.ex.apply_change(dep, rec)

    def test_audit_log_records_the_workflow(self):
        approve_all(self.approvals, self.reqs)
        dep, golive = self.create()
        self.approvals.decide(golive.id, approver="owner-1", role="owner", approve=True,
                              max_spend_minor=dep.lifetime_budget_total_minor)
        self.ex.go_live(dep)
        actions = [e["action"] for e in self.audit.entries]
        for expected in ("step1.profile_received", "step2.readiness", "step7.compliance", "approval.requested.PLAN",
                         "approval.approved.PLAN", "approval.approved.COMPLIANCE_REVIEW", "deployment.created_paused",
                         "approval.approved.GO_LIVE", "golive.done"):
            self.assertIn(expected, actions)
        self.assertLess(actions.index("approval.approved.PLAN"), actions.index("deployment.start"))
        self.assertLess(actions.index("approval.approved.GO_LIVE"), actions.index("golive.done"))
        golive_entry = next(e for e in self.audit.entries if e["action"] == "approval.approved.GO_LIVE")
        self.assertEqual(golive_entry["actor"], "owner:owner-1")
        self.assertEqual(golive_entry["details"]["max_spend_minor"], dep.lifetime_budget_total_minor)
        self.assertTrue(all(e["tenant_id"] == self.profile.tenant_id for e in self.audit.entries))
        self.assertFalse(any("tok-SECRET" in json.dumps(e) for e in self.audit.entries))
        self.assertTrue(self.audit.verify())


# ======================================================================================== meta client

class ClientTests(unittest.TestCase):
    def client(self, fake, allowed=("act_1",)):
        s = InMemorySecretStore({meta_token_secret_name("T1"): "tok"})
        self.sleeps = []
        return MetaGraphClient("T1", s, AssetGuard("T1", set(allowed)), transport=fake,
                               sleep=self.sleeps.append, rng=lambda: 1.0)

    def test_other_tenants_account_rejected(self):
        fake = FakeMetaTransport()
        with self.assertRaises(AssetNotAllowed):
            self.client(fake).get("act_2/campaigns")
        self.assertEqual(fake.requests, [])

    def test_rate_limit_waits_from_buc_header_then_succeeds(self):
        fake = FakeMetaTransport()
        buc = json.dumps({"act_1": [{"type": "ads_management", "call_count": 100, "total_cputime": 20,
                                     "total_time": 20, "estimated_time_to_regain_access": 2}]})
        fake.fail_queue = [HttpResponse(400, {"x-business-use-case-usage": buc},
                                        {"error": {"code": 17, "message": "User request limit reached"}})]
        res = self.client(fake).get("act_1/campaigns", {"filtering": [{"value": ""}]})
        self.assertEqual(res, {"data": []})
        self.assertIn(120.0, self.sleeps)

    def test_long_rate_limit_raises_for_requeue(self):
        fake = FakeMetaTransport()
        buc = json.dumps({"act_1": [{"call_count": 100, "estimated_time_to_regain_access": 60}]})
        fake.fail_queue = [HttpResponse(400, {"x-business-use-case-usage": buc}, {"error": {"code": 80004}})]
        with self.assertRaises(RateLimitedError):
            self.client(fake).get("act_1/campaigns")

    def test_token_error_not_retried(self):
        fake = FakeMetaTransport()
        fake.fail_queue = [HttpResponse(400, {}, {"error": {"code": 190, "message": "expired"}})] * 3
        with self.assertRaises(TokenInvalidError):
            self.client(fake).get("act_1")
        self.assertEqual(len(fake.requests), 1)

    def test_invalid_param_not_retried(self):
        fake = FakeMetaTransport()
        fake.fail_queue = [HttpResponse(400, {}, {"error": {"code": 100, "message": "bad"}})]
        with self.assertRaises(InvalidRequestError):
            self.client(fake).post("act_1/campaigns", {"status": "PAUSED"})


# ======================================================================================== analytics / optimization / demo

class AnalyticsOptimizationTests(unittest.TestCase):
    def test_metrics_math_and_zero_division(self):
        m = metrics_from_row({"impressions": "2000", "inline_link_clicks": "40", "spend": "400.50",
                              "actions": [{"action_type": "lead", "value": "4"}]}, "leads")
        self.assertEqual(m.spend_minor, 40050)
        self.assertEqual(m.cost_per_result_minor, 10012)
        self.assertEqual(m.cpm_minor, 20025)
        empty = metrics_from_row({}, "leads")
        self.assertIsNone(empty.link_ctr)
        self.assertIsNone(empty.cost_per_result_minor)

    def test_narrative_checks(self):
        self.assertEqual(check_narrative_numbers("Spent 9,800 and got 29 chats; expect 30% more", {"9800", "29"}), ["30"])
        self.assertTrue(check_narrative_promises("You can expect 3X more enquiries next month"))
        self.assertFalse(check_narrative_promises("29 WhatsApp chats were started for Rs 9,800."))

    def test_end_to_end_recommendation_flow_and_simulated_label(self):
        profile, conn, brief, audit, approvals, orch, fake, client, ex = build()
        res = orch.prepare_plan(profile, conn, brief, mode="live", variants_per_language=2)
        approve_all(approvals, res.approvals)
        dep, golive = orch.execute(ex, res.plan, conn, lambda a: b"img", {a.id: a for a in profile.assets})
        approvals.decide(golive.id, approver="o", role="owner", approve=True, max_spend_minor=dep.lifetime_budget_total_minor)
        orch.go_live(ex, dep)
        simulate_insights(fake, dep)
        mon = orch.monitor(AnalyticsAgent(client, llm=demo_llm(CANNED)), OptimizationAgent(), dep, res.plan,
                           "2026-12-01", "2026-12-05", days_elapsed=5)
        self.assertEqual([r.id for r in mon.recommendations], ["rec_pause_ad_as1_v2"])
        self.assertTrue(mon.report["data_source"].startswith("SIMULATED"))
        self.assertEqual(mon.report["summary"]["source"], "code")          # invented "3X" forecast rejected
        rec = mon.recommendations[0]
        with self.assertRaises(ApprovalRequired):
            orch.apply(ex, dep, rec)
        approvals.decide(mon.approvals[0].id, approver="o", role="owner", approve=True)
        orch.apply(ex, dep, rec)
        self.assertEqual(fake.objects[dep.ad_ids["ad_as1_v2"]]["status"], "PAUSED")
        self.assertEqual(mon.report["total"]["results"], 29)

    def test_demo_mode_runs_offline(self):
        with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(io.StringIO()) as buf:
            self.assertEqual(run_demo.main(["--out", d]), 0)
            summary = json.loads((Path(d) / "demo_summary.json").read_text(encoding="utf-8"))
        self.assertIn("Real Meta network calls attempted: 0", buf.getvalue())
        self.assertEqual(summary["real_meta_network_calls"], 0)
        self.assertEqual(summary["live_readiness_of_unmodified_profile"]["status"], "BLOCKED")
        self.assertEqual(summary["approved_variants"], ["v1", "v2", "v3", "v4"])
        self.assertTrue(summary["audit_chain_valid"])

    def test_audit_tamper_detected(self):
        a = AuditLog()
        a.record("T", "x", "one", {})
        a.record("T", "x", "two", {})
        self.assertTrue(a.verify())
        a.entries[0]["details"]["sneaky"] = 1
        self.assertFalse(a.verify())


if __name__ == "__main__":
    unittest.main()
