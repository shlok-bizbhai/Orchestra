"""Meta Ads orchestrator: the 14-step workflow as an explicit state machine (docs/architecture.md).

Steps 1-8  prepare_plan()   -> readiness, strategy, creatives, compliance, approval requests (no Meta writes)
Step 9     execute()        -> create PAUSED (needs PLAN approval), then request GO_LIVE approval
           go_live()        -> activate (needs GO_LIVE approval with spend cap)
Steps 10-14 monitor()       -> insights, KPIs, recommendations (each needs OPTIMIZATION approval), report
            apply()         -> apply one approved recommendation
In production each call is a queue job and the state is persisted per campaign.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from .analytics import AnalyticsAgent
from .approvals import ApprovalRequest, ApprovalStore
from .audit import AuditLog
from .compliance import ComplianceAgent
from .creative import CreativeAgent
from .execution import ExecutionAgent
from .llm import LLM
from .models import (Asset, CampaignBrief, CampaignPlan, ClientProfile, Deployment, MetaConnection, ReadinessReport,
                     ReadinessStatus, Recommendation, format_inr, sha256_json)
from .optimization import OptimizationAgent
from .readiness import ReadinessAgent
from .strategy import StrategyAgent


@dataclass
class PlanResult:
    state: str
    readiness: ReadinessReport
    plan: CampaignPlan | None = None
    approvals: list[ApprovalRequest] = field(default_factory=list)


@dataclass
class MonitorResult:
    report: dict
    recommendations: list[Recommendation]
    approvals: list[ApprovalRequest]


class MetaAdsOrchestrator:
    def __init__(self, *, llm: LLM, approvals: ApprovalStore, audit: AuditLog,
                 compliance: ComplianceAgent | None = None, readiness: ReadinessAgent | None = None):
        self.llm, self.approvals, self.audit = llm, approvals, audit
        self.readiness = readiness or ReadinessAgent()
        self.strategy = StrategyAgent(llm)
        self.creative = CreativeAgent(llm)
        self.compliance = compliance or ComplianceAgent(llm=llm)

    # ---------------------------------------------------------------- steps 1-8
    def prepare_plan(self, profile: ClientProfile, conn: MetaConnection | None, brief: CampaignBrief,
                     mode: str = "live", variants_per_language: int = 3) -> PlanResult:
        t = profile.tenant_id
        self.audit.record(t, "orchestrator", "step1.profile_received", {"profile_hash": sha256_json(profile)})

        readiness = self.readiness.check(profile, conn, brief, mode=mode)
        self.audit.record(t, "readiness", "step2.readiness", {"status": readiness.status,
                                                              "issues": [i.code for i in readiness.issues]})
        if readiness.status != ReadinessStatus.READY:
            return PlanResult("READINESS_FAILED", readiness)

        strategy = self.strategy.propose(profile, brief, conn)                          # steps 3-5
        self.audit.record(t, "strategy", "step3-5.strategy", {"strategy_hash": sha256_json(strategy),
                                                              "objective": strategy.objective})
        creatives = self.creative.generate(profile, brief, strategy, variants_per_language)   # step 6
        self.audit.record(t, "creative", "step6.creatives", {"count": len(creatives),
                                                             "hash": sha256_json(creatives)})
        report = self.compliance.review(profile, brief, strategy, creatives)           # step 7
        strategy.special_ad_categories = list(report.special_ad_categories)
        self.audit.record(t, "compliance", "step7.compliance", {
            "passed": report.passed, "approved": report.approved_variant_ids,
            "blocked": report.blocked_variant_ids, "needs_human_review": report.needs_human_review,
            "pack": report.policy_pack_version})
        plan = CampaignPlan(tenant_id=t, brief=brief, strategy=strategy, creatives=creatives, compliance=report)
        if not report.passed:
            return PlanResult("COMPLIANCE_FAILED", readiness, plan)

        h = plan.plan_hash()                                                            # step 8
        reqs = []
        if report.needs_human_review:
            reqs.append(self.approvals.request(t, "COMPLIANCE_REVIEW", h,
                                               "Compliance review of flagged plan",
                                               {"findings": [f.rule_id for f in report.findings
                                                             if f.severity == "REVIEW"]}))
        reqs.append(self.approvals.request(
            t, "PLAN", h,
            f"Approve Meta campaign plan: {strategy.objective}, {len(plan.approved_creatives())} ads, "
            f"{format_inr(strategy.total_budget_minor)} total, {brief.start_date} to {brief.end_date}. "
            "Approving creates the campaign PAUSED; nothing spends until you approve go-live.",
            {"plan_hash": h}))
        return PlanResult("AWAITING_PLAN_APPROVAL", readiness, plan, reqs)

    # ---------------------------------------------------------------- step 9
    def execute(self, executor: ExecutionAgent, plan: CampaignPlan, conn: MetaConnection,
                asset_loader: Callable[[Asset], bytes], assets: dict[str, Asset]) -> tuple[Deployment, ApprovalRequest]:
        dep = executor.create_paused(plan, conn, asset_loader, assets)
        req = self.approvals.request(
            plan.tenant_id, "GO_LIVE", dep.deployment_hash(),
            f"Go live: campaign {dep.campaign_id} with {len(dep.ad_ids)} ads. Maximum spend "
            f"{format_inr(dep.lifetime_budget_total_minor)} from {plan.brief.start_date} to {plan.brief.end_date}.",
            {"campaign_id": dep.campaign_id}, max_spend_minor=dep.lifetime_budget_total_minor)
        return dep, req

    def go_live(self, executor: ExecutionAgent, dep: Deployment) -> Deployment:
        return executor.go_live(dep)

    # ---------------------------------------------------------------- steps 10-14
    def monitor(self, analytics: AnalyticsAgent, optimizer: OptimizationAgent, dep: Deployment,
                plan: CampaignPlan, since: str, until: str, days_elapsed: int) -> MonitorResult:
        campaign_rows, ad_rows = analytics.fetch(dep, since, until)                      # step 10
        report = analytics.build_report(dep, plan.strategy, campaign_rows, ad_rows, since, until)   # 11, 14
        recs = optimizer.recommend(dep, plan.strategy, report, days_elapsed)            # step 12
        reqs = []
        for r in recs:                                                                   # step 13 (request)
            self.audit.record(dep.tenant_id, "optimizer", "step12.recommendation",
                              {"id": r.id, "rule": r.rule, "change": r.change, "evidence": r.evidence})
            if r.requires_approval:
                reqs.append(self.approvals.request(dep.tenant_id, "OPTIMIZATION", r.change_hash(), r.summary,
                                                   {"recommendation_id": r.id, "risk": r.risk}))
        return MonitorResult(report, recs, reqs)

    def apply(self, executor: ExecutionAgent, dep: Deployment, rec: Recommendation) -> None:
        executor.apply_change(dep, rec)
