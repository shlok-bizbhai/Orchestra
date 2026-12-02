"""Demo Mode: one business advertising its services on Meta, run end to end OFFLINE.

    python -m bizbhai_orchestration.demo.run_demo [--config FILE.json] [--out DIR] [--claude]

The default configuration (fictional_business.json) is entirely fictional.

What is simulated:
  - Budget, dates, area, Meta IDs, images, owner confirmations and approvals: SIMULATION ONLY
    (config -> "simulation_only"), clearly labelled and refused by the live path.
  - Meta API: simulated in memory (FakeMetaTransport). Network access is disabled in the Meta client for the run.
  - Strategy text, ad copy, compliance second opinion, report summary: scripted text from config -> "canned_ai"
    by default; --claude uses the real Claude API for those (needs Anthropic credentials, and sends the
    configured profile to Anthropic). Meta stays simulated either way.
  - Performance numbers: synthetic, labelled SIMULATED in every output.
"""
from __future__ import annotations

import argparse
import copy
import json
import re
import sys
from datetime import date, timedelta
from pathlib import Path

from ..meta_ads import meta_client as meta_client_module
from ..meta_ads import policy_pack
from ..meta_ads.analytics import RESULT_ACTION_TYPES, AnalyticsAgent
from ..meta_ads.approvals import ApprovalStore
from ..meta_ads.audit import AuditLog
from ..meta_ads.compliance import ComplianceAgent
from ..meta_ads.execution import ExecutionAgent, ExecutionError
from ..meta_ads.llm import ClaudeLLM, FakeLLM
from ..meta_ads.meta_client import AssetGuard, FakeMetaTransport, MetaGraphClient
from ..meta_ads.models import Asset, ClientProfile, Provenance, format_inr, to_jsonable
from ..meta_ads.optimization import OptimizationAgent
from ..meta_ads.orchestrator import MetaAdsOrchestrator
from ..meta_ads.profile_loader import load_brief, load_connection, load_profile
from ..meta_ads.secrets import InMemorySecretStore, meta_token_secret_name

HERE = Path(__file__).parent
DEFAULT_CONFIG = HERE / "fictional_business.json"
SIM_LABEL = "SIMULATION ONLY - not owner-approved values"
# The demo pins "today" to the policy pack's verification date so it stays reproducible. Anything else that uses
# ComplianceAgent gets the real date, and a stale pack fails closed.
DEMO_TODAY = date.fromisoformat(policy_pack.PACK_LAST_VERIFIED)
CANNED_TASKS = ("strategy", "creative", "compliance_review", "report_summary")


# ------------------------------------------------------------------------------------------------ config

class ConfigError(ValueError):
    pass


_CREDENTIAL_KEYS = {"access_token", "app_secret", "appsecret_proof", "api_key", "client_secret", "password",
                    "secret", "token"}
_CREDENTIAL_VALUES = re.compile(r"\bEAA[A-Za-z0-9]{20,}|\bsk-ant-[A-Za-z0-9_-]{8,}")


def _reject_credentials(obj, where: str = "config") -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k.lower() in _CREDENTIAL_KEYS:
                raise ConfigError(f"{where}.{k}: credentials must never be stored in a demo configuration")
            _reject_credentials(v, f"{where}.{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            _reject_credentials(v, f"{where}[{i}]")
    elif isinstance(obj, str) and _CREDENTIAL_VALUES.search(obj):
        raise ConfigError(f"{where}: looks like a credential; remove it")


def validate_config(data: dict) -> None:
    """Refuse any configuration that is not unmistakably simulation-only."""
    if not isinstance(data, dict):
        raise ConfigError("configuration must be a JSON object")
    _reject_credentials(data)
    for section, keys in (("profile", ("tenant_id",)),
                          ("proposed_campaign", ("objective_text", "goal", "destination")),
                          ("simulation_only", ("simulated_owner_confirmations", "assets", "connection", "brief"))):
        lacking = [k for k in keys if k not in (data.get(section) or {})]
        if lacking:
            raise ConfigError(f"'{section}' is missing: {', '.join(lacking)}")
    sim = data["simulation_only"]
    conn, brief = sim["connection"], sim["brief"]
    if brief.get("simulation_only") is not True:
        raise ConfigError("simulation_only.brief.simulation_only must be true")
    if brief.get("goal_provenance") != "SIMULATION_ONLY":
        raise ConfigError("simulation_only.brief.goal_provenance must be SIMULATION_ONLY")
    if not all(g.get("provenance") == "SIMULATION_ONLY" for g in brief.get("geo", [])):
        raise ConfigError("every area in simulation_only.brief.geo must have provenance SIMULATION_ONLY")
    if conn.get("tenant_id") != data["profile"]["tenant_id"]:
        raise ConfigError("simulation_only.connection.tenant_id must match profile.tenant_id")
    if not str(conn.get("ad_account_id", "")).startswith("act_SIM"):
        raise ConfigError("simulation_only.connection.ad_account_id must start with 'act_SIM' (no real Meta IDs)")
    for k in ("business_id", "page_id", "instagram_user_id", "pixel_id"):
        if conn.get(k) and not str(conn[k]).startswith("SIM"):
            raise ConfigError(f"simulation_only.connection.{k} must start with 'SIM' (no real Meta IDs)")
    for a in sim["assets"]:
        if not str(a.get("path", "")).startswith("simulation://"):
            raise ConfigError(f"simulation_only.assets '{a.get('id')}' must use a simulation:// path")


def load_data(path: str | Path = DEFAULT_CONFIG) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except OSError as e:
        raise ConfigError(f"cannot read {path}: {e.strerror}") from e
    except ValueError as e:
        raise ConfigError(f"{path} is not valid UTF-8 JSON: {e}") from e
    validate_config(data)
    return data


def apply_simulation(profile: ClientProfile, sim: dict, audit: AuditLog | None = None) -> ClientProfile:
    """Return a copy of the profile with the labelled Demo Mode stand-ins applied.

    The copy is marked is_demo=True, so readiness blocks it in live mode."""
    p = copy.deepcopy(profile)
    conf = sim["simulated_owner_confirmations"]
    p.is_demo = True
    p.intake_confirmed = bool(conf.get("intake_confirmed"))
    for f in conf.get("fields", []):
        p.field_provenance[f] = Provenance.OWNER_CONFIRMED.value
        p.notes[f] = "SIMULATED owner confirmation (Demo Mode). " + p.notes.get(f, "")
    ids = set(conf.get("claims", []))
    for c in p.claims:
        if c.id in ids:
            c.provenance = Provenance.OWNER_CONFIRMED
            c.evidence = "SIMULATED owner confirmation (Demo Mode). " + c.evidence
    for k, v in conf.get("consents", {}).items():
        setattr(p.consents, k, v)
    p.assets = p.assets + [Asset(**{k: v for k, v in a.items() if not k.startswith("_")}) for a in sim["assets"]]
    if audit:
        audit.record(p.tenant_id, "demo", "simulation.applied",
                     {"label": SIM_LABEL, "confirmed_fields": conf.get("fields", []), "confirmed_claims": sorted(ids),
                      "consents": conf.get("consents", {}), "assets": [a["id"] for a in sim["assets"]]})
    return p


# ------------------------------------------------------------------------------------------------ canned AI

def demo_llm(canned: dict | None) -> FakeLLM:
    """Scripted responses (config -> "canned_ai") standing in for Claude, so Demo Mode runs offline."""
    lacking = [t for t in CANNED_TASKS if t not in (canned or {})]
    if lacking:
        raise ConfigError(f"'canned_ai' is missing: {', '.join(lacking)} (add them, or use --claude)")
    return FakeLLM({t: (lambda _prompt, t=t: copy.deepcopy(canned[t])) for t in CANNED_TASKS})


# (impressions, reach, link clicks, clicks, spend as basis points of the lifetime budget, results)
_SYNTHETIC_ADS = [(9800, 7400, 132, 170, 1033, 14), (8200, 6300, 33, 52, 900, 2),
                  (9100, 6900, 121, 150, 1100, 12), (1500, 1300, 19, 24, 233, 1)]


def simulate_insights(fake: FakeMetaTransport, dep, result_kpi: str = "conversations_started") -> None:
    """Synthetic insights rows (SIMULATED) for whatever ads were deployed. Not real campaign performance."""
    action_types = RESULT_ACTION_TYPES.get(result_kpi, [])[:1]

    def row(imp, reach, link, clicks, spend_minor, results):
        return {"impressions": str(imp), "reach": str(reach), "inline_link_clicks": str(link), "clicks": str(clicks),
                "spend": f"{spend_minor / 100:.2f}",
                "actions": [{"action_type": a, "value": str(results)} for a in action_types]}

    totals = [0] * 6
    rows = []
    for i, ad_id in enumerate(dep.ad_ids.values()):
        imp, reach, link, clicks, spend_bp, results = _SYNTHETIC_ADS[i % len(_SYNTHETIC_ADS)]
        vals = (imp, reach, link, clicks, dep.lifetime_budget_total_minor * spend_bp // 10000, results)
        totals = [a + b for a, b in zip(totals, vals)]
        rows.append({"ad_id": ad_id, **row(*vals)})
    totals[1] = round(totals[1] * 0.81)                      # people overlap across ads
    fake.insights[f"{dep.campaign_id}:ad"] = rows
    fake.insights[f"{dep.campaign_id}:campaign"] = [
        {**row(*totals), "frequency": f"{totals[0] / max(totals[1], 1):.2f}"}]


# ------------------------------------------------------------------------------------------------ safety

class NetworkGuard:
    """Replaces urllib's urlopen inside the Meta client for the whole run. Any real call raises and is counted."""

    def __init__(self):
        self.attempts = 0
        self._orig = None

    def __enter__(self):
        self._orig = meta_client_module.urllib.request.urlopen

        def blocked(*a, **k):
            self.attempts += 1
            raise RuntimeError("Demo Mode: real network access to the Meta API is disabled")
        meta_client_module.urllib.request.urlopen = blocked
        return self

    def __exit__(self, *exc):
        meta_client_module.urllib.request.urlopen = self._orig
        return False


def h(title: str) -> None:
    print("\n" + "=" * 78 + f"\n{title}\n" + "=" * 78)


# ------------------------------------------------------------------------------------------------ main

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Simulation-only Meta Ads demo. Never contacts Meta.")
    ap.add_argument("--config", default=str(DEFAULT_CONFIG),
                    help="demo configuration JSON (default: the fictional sample business)")
    ap.add_argument("--out", help="output folder (default: demo_output/<config name>)")
    ap.add_argument("--claude", action="store_true",
                    help="use the real Claude API for text (sends the profile to Anthropic; Meta stays simulated)")
    args = ap.parse_args(argv)
    try:
        data = load_data(args.config)
        llm = ClaudeLLM() if args.claude else demo_llm(data.get("canned_ai"))
    except ConfigError as e:
        print(f"Configuration refused: {e}", file=sys.stderr)
        return 2
    except ImportError:
        print("--claude needs the Anthropic SDK: pip install -r requirements-optional.txt", file=sys.stderr)
        return 2
    out = Path(args.out) if args.out else Path("demo_output") / Path(args.config).stem
    out.mkdir(parents=True, exist_ok=True)
    (out / "audit.jsonl").unlink(missing_ok=True)

    with NetworkGuard() as net:
        rc = run(data, out, llm, args.claude, net)
    print(f"\nReal Meta network calls attempted: {net.attempts} (network disabled for the whole run)")
    return rc


def run(data: dict, out: Path, llm, use_claude: bool, net: NetworkGuard) -> int:
    base_profile = load_profile(data["profile"])
    sim = data["simulation_only"]
    tenant = base_profile.tenant_id

    audit = AuditLog(out / "audit.jsonl")
    approvals = ApprovalStore(audit)
    facts_label = ("FICTIONAL sample business; no real company, person, price or claim" if data.get("fictional") is True
                   else "from the supplied configuration; only fields tagged OWNER_CONFIRMED are confirmed")
    print(f"Business: {base_profile.business_name} [{facts_label}]")
    ai_source = "Claude API" if use_claude else "canned demo responses (FakeLLM), standing in for Claude"
    orch = MetaAdsOrchestrator(llm=llm, approvals=approvals, audit=audit,
                               compliance=ComplianceAgent(llm=llm, today=DEMO_TODAY))

    # ---- 1. The unmodified profile in live mode: what is missing
    h("Step 2 (LIVE mode): readiness of the unmodified profile for the proposed campaign")
    proposed = load_brief({"goal": data["proposed_campaign"]["goal"], "goal_provenance": "AI_GENERATED",
                           "destination": data["proposed_campaign"]["destination"]})
    live = orch.readiness.check(base_profile, None, proposed, mode="live")
    print(f"Proposed (AI recommendation, not owner-confirmed): {data['proposed_campaign']['objective_text']}")
    print(f"Status: {live.status}")
    for sev in ("blocker", "missing", "warning"):
        items = [i for i in live.issues if i.severity == sev]
        print(f"  {sev.upper()} ({len(items)}):")
        for i in items:
            print(f"    {i.code}: {i.message[:120]}")
    (out / "readiness_live.json").write_text(json.dumps(to_jsonable(live), indent=2, ensure_ascii=False),
                                                     encoding="utf-8")

    # ---- 2. Apply the labelled simulation overlay
    h(f"Demo Mode: applying the simulation overlay ({SIM_LABEL})")
    profile = apply_simulation(base_profile, sim, audit)
    conn, brief = load_connection(sim["connection"]), load_brief(sim["brief"])
    conf = sim["simulated_owner_confirmations"]
    print(f"  Simulated owner confirmations: intake + {len(conf['fields'])} fields + {len(conf['claims'])} low-risk USPs")
    print("  NOT confirmed (stay blocked): " + ", ".join(c.id for c in list(profile.claims) + list(profile.offers)
                                                       if c.provenance != Provenance.OWNER_CONFIRMED))
    print(f"  Simulated budget {format_inr(brief.total_budget_minor)}, {brief.start_date} to {brief.end_date}, "
          f"area {brief.geo[0].label}; Meta account {conn.ad_account_id} (simulated)")

    h("Steps 1-8 (dry run): readiness -> strategy -> creatives -> compliance -> approval requests")
    res = orch.prepare_plan(profile, conn, brief, mode="dry_run", variants_per_language=2)
    print(f"Readiness: {res.readiness.status} ({len(res.readiness.issues)} warnings; simulated items are marked "
          "SIMULATED)")
    print(f"State: {res.state}")
    if res.state != "AWAITING_PLAN_APPROVAL":
        for i in res.readiness.issues:
            if i.severity != "warning":
                print(f"  {i.severity.upper()} {i.code}: {i.message}")
        for f in res.plan.compliance.findings if res.plan else []:
            if f.severity == "BLOCK":
                print(f"  {f.variant_id} BLOCK {f.rule_id}: {f.excerpt!r}")
        print("  Stopped: the plan did not reach approval.")
        return 1
    plan = res.plan
    s = plan.strategy
    print(f"\nStrategy ({ai_source} for the text; code for the numbers):")
    print(f"  {s.objective} / optimise {s.optimization_goal} / destination {s.destination_type}")
    print(f"  Budget {format_inr(s.total_budget_minor)} (SIMULATED) over {s.duration_days} days; ad sets: "
          + ", ".join(f"{a.key} {format_inr(a.lifetime_budget_minor)} {a.placements}" for a in s.ad_sets))
    print(f"  Audience: {s.ad_sets[0].audience_description}")
    print("\nCreatives and compliance:")
    by_variant: dict[str, list] = {}
    for f in plan.compliance.findings:
        by_variant.setdefault(f.variant_id, []).append(f)
    for v in plan.creatives:
        verdict = "APPROVED" if v.id in plan.compliance.approved_variant_ids else "BLOCKED"
        print(f"  {v.id} [{v.language}] {verdict}: {v.headline!r}")
        for f in by_variant.get(v.id, []):
            if f.severity != "INFO":
                print(f"      {f.severity} {f.rule_id}: '{f.excerpt}'")
    for f in by_variant.get("*", []):
        print(f"  plan-level {f.severity} {f.rule_id}: {f.message[:90]}")
    print(f"  Special ad categories: {plan.compliance.special_ad_categories or 'none'}; "
          f"human compliance review needed: {plan.compliance.needs_human_review}")

    h("Step 8: approvals (SIMULATED human decisions)")
    for r in res.approvals:
        role = "compliance_reviewer" if r.kind == "COMPLIANCE_REVIEW" else "owner"
        approvals.decide(r.id, approver=f"SIMULATED-{role}", role=role, approve=True, note="Demo Mode simulation")
        print(f"  {r.kind} approved by SIMULATED {role}: {r.summary[:95]}")

    secrets = InMemorySecretStore({meta_token_secret_name(tenant): "sim-token-not-real", "meta/app_secret": "sim"})
    assets = {a.id: a for a in profile.assets}

    h("Safety check: the same simulation plan against the REAL Meta transport")
    real_client = MetaGraphClient(tenant, secrets, AssetGuard(tenant, conn.allowed_ids()), audit=audit,
                                  sleep=lambda _s: None)        # default transport = real HTTPS (urllib)
    try:
        ExecutionAgent(real_client, approvals, audit).create_paused(plan, conn, lambda a: b"", assets)
        print("  UNEXPECTED: execution was allowed")
        return 1
    except ExecutionError as e:
        print(f"  Refused before any request: {e}")

    h("Step 9: create PAUSED in the SIMULATED Meta API, then go-live (SIMULATED approval)")
    fake = FakeMetaTransport()
    client = MetaGraphClient(tenant, secrets, AssetGuard(tenant, conn.allowed_ids()), transport=fake, audit=audit,
                             sleep=lambda _s: None)
    executor = ExecutionAgent(client, approvals, audit)
    dep, golive_req = orch.execute(executor, plan, conn, lambda a: b"simulated-image-bytes", assets)
    writes = [r for r in fake.requests if r["method"] == "POST"]
    print(f"  Simulated campaign {dep.campaign_id}, ad set {list(dep.adset_ids.values())}, {len(dep.ad_ids)} ads")
    print(f"  {len(writes)} simulated POSTs, {sum('execution_options' in r['params'] for r in writes)} of them validate_only")
    statuses = {r['params'].get('status') for r in writes if r['path'].split('/')[-1] in ('campaigns', 'adsets', 'ads')
                and 'execution_options' not in r['params']}
    print(f"  Statuses used at creation: {statuses}")
    adset_req = next(r for r in writes if r["path"].endswith("/adsets") and "execution_options" not in r["params"])
    print(f"  Targeting sent: {json.dumps(adset_req['params']['targeting'])}")
    approvals.decide(golive_req.id, approver="SIMULATED-owner", role="owner", approve=True,
                     max_spend_minor=dep.lifetime_budget_total_minor)
    orch.go_live(executor, dep)
    print(f"  Go-live approved (SIMULATED) with cap {format_inr(dep.lifetime_budget_total_minor)} -> {dep.status} "
          "in the simulated API only")

    start = date.fromisoformat(brief.start_date)
    days = min(5, s.duration_days)
    h(f"Steps 10-14: monitor, analyse, recommend (day {days} of {s.duration_days}, SIMULATED insights)")
    simulate_insights(fake, dep, s.kpis[0].name)
    mon = orch.monitor(AnalyticsAgent(client, llm=llm), OptimizationAgent(), dep, plan,
                       since=brief.start_date, until=(start + timedelta(days=days - 1)).isoformat(),
                       days_elapsed=days)
    r = mon.report
    t = r["total"]
    print(f"  Data source: {r['data_source']}")
    print(f"  Spend {format_inr(t['spend_minor'])} of {format_inr(r['budget']['lifetime_total_minor'])} "
          f"({r['budget']['spent_pct']}%), {r['result_kpi']} {t['results']}, cost/result "
          f"{format_inr(t['cost_per_result_minor'])}, link CTR {t['link_ctr_pct']}%, CPM {format_inr(t['cpm_minor'])}")
    print(f"  Ranking: {r['ranking_by_cost_per_result']}; not enough data: {r['not_enough_data']}")
    print(f"  Summary ({r['summary']['source']}): {r['summary']['text']}")
    if "rejected_llm_text" in r["summary"]:
        print(f"  (AI summary rejected: {r['summary']['rejected_llm_text']!r}; numbers not in the data "
              f"{r['summary']['unknown_numbers']}, promises {r['summary']['promises']})")
    for rec in mon.recommendations:
        print(f"  Recommendation {rec.id} [{rec.rule}, needs approval={rec.requires_approval}]: {rec.summary}")

    h("Step 13: SIMULATED owner approves the recommendation; executor applies it (simulated API)")
    for req, rec in zip(mon.approvals, [x for x in mon.recommendations if x.requires_approval]):
        approvals.decide(req.id, approver="SIMULATED-owner", role="owner", approve=True)
        orch.apply(executor, dep, rec)
        print(f"  Applied {rec.id}: ad {dep.ad_ids[rec.target_key]} -> {fake.objects[dep.ad_ids[rec.target_key]]['status']}")

    h("Audit")
    print(f"  {len(audit.entries)} audit entries, hash chain valid: {audit.verify()}")
    print(f"  Token appears in audit log: {any('sim-token-not-real' in json.dumps(e) for e in audit.entries)}")

    labels = {
        "business_facts": facts_label,
        "simulation_only": SIM_LABEL + ": budget, dates, area, Meta IDs, images, owner confirmations, approvals",
        "ai_generated": f"strategy text, ad copy, compliance second opinion, report summary ({ai_source})",
        "meta_execution": "SIMULATED in memory; no request left this machine",
        "human_approvals": "SIMULATED",
        "performance": "SIMULATED synthetic insights; not real campaign performance",
    }
    (out / "plan.json").write_text(json.dumps({"labels": labels, "state": res.state, "plan": to_jsonable(plan)},
                                              ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "report.json").write_text(json.dumps({"labels": labels, **r}, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "meta_requests.json").write_text(json.dumps({"labels": labels, "simulated_requests": fake.requests},
                                                       ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "demo_summary.json").write_text(json.dumps({
        "labels": labels,
        "live_readiness_of_unmodified_profile": {"status": str(live.status),
                                        "blockers": [i.code for i in live.issues if i.severity == "blocker"],
                                        "missing": [i.code for i in live.issues if i.severity == "missing"]},
        "approved_variants": plan.compliance.approved_variant_ids,
        "blocked_variants": {v: sorted({f.rule_id for f in by_variant.get(v, []) if f.severity == "BLOCK"})
                             for v in plan.compliance.blocked_variant_ids},
        "simulated_campaign_id": dep.campaign_id,
        "recommendations": [x.id for x in mon.recommendations],
        "audit_entries": len(audit.entries), "audit_chain_valid": audit.verify(),
        "real_meta_network_calls": net.attempts,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nWrote {out}/readiness_live.json, plan.json, report.json, meta_requests.json, "
          "demo_summary.json, audit.jsonl")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")     # Windows consoles may lack some scripts
    sys.exit(main())
