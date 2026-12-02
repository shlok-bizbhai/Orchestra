"""Agent G — Optimization. Rules produce Recommendations; nothing is applied here.

At autonomy level 0 (the launch default) every recommendation needs owner approval (Gate 3).
No rule can raise the total budget, extend dates or change geography.
"""
from __future__ import annotations

from dataclasses import dataclass

from .analytics import median_or_none
from .models import CampaignStrategy, Deployment, Recommendation, format_inr


@dataclass
class OptimizationConfig:
    min_impressions: int = 1000
    min_results_per_adset: int = 5
    ctr_ratio: float = 0.5          # ad link CTR below 50% of the median ...
    cpr_ratio: float = 1.5          # ... and cost/result above 1.5x the median -> underperformer
    fatigue_frequency: float = 3.5
    budget_gap_ratio: float = 1.3   # worse ad set's cost/result must be 30%+ above the better one
    max_shift_bp: int = 2000        # move at most 20% of the worse ad set's remaining budget
    pace_ratio: float = 1.5         # spend > 1.5x expected pace -> anomaly
    autonomy_level: int = 0         # 0 = recommend only


class OptimizationAgent:
    def __init__(self, config: OptimizationConfig | None = None):
        self.cfg = config or OptimizationConfig()

    def recommend(self, dep: Deployment, strategy: CampaignStrategy, report: dict,
                  days_elapsed: int) -> list[Recommendation]:
        recs: list[Recommendation] = []
        cfg = self.cfg
        ads, adsets, total = report["ads"], report["ad_sets"], report["total"]

        # 1. Pacing / anomaly (checked first; most urgent)
        expected = dep.lifetime_budget_total_minor * max(days_elapsed, 0) / max(strategy.duration_days, 1)
        if expected and total["spend_minor"] > cfg.pace_ratio * expected:
            recs.append(Recommendation(
                id="rec_pacing_campaign", rule="SPEND_PACING", target_level="campaign", target_key="c",
                summary=f"Spend {format_inr(total['spend_minor'])} is well ahead of the expected "
                        f"{format_inr(int(expected))} for day {days_elapsed}. Consider pausing to review.",
                evidence={"spend_minor": total["spend_minor"], "expected_minor": int(expected)},
                change={"action": "pause_campaign"}, risk="high"))

        # 2. No delivery
        if days_elapsed >= 1 and total["impressions"] == 0:
            recs.append(Recommendation(
                id="rec_nodelivery_campaign", rule="NO_DELIVERY", target_level="campaign", target_key="c",
                summary="No impressions after a day live: check Meta review status, payment method and audience size.",
                evidence={"impressions": 0, "days_elapsed": days_elapsed},
                change={"action": "none"}, risk="medium", requires_approval=False))

        # 3. Underperforming ads (only among ads with enough data, never the last ad in an ad set)
        comparable = {k: m for k, m in ads.items() if m["impressions"] >= cfg.min_impressions}
        if len(comparable) >= 2:
            med_ctr = median_or_none(m["link_ctr_pct"] for m in comparable.values())
            med_cpr = median_or_none(m["cost_per_result_minor"] for m in comparable.values())
            active_per_adset: dict[str, int] = {}
            for k in ads:
                active_per_adset[k.split("_")[1]] = active_per_adset.get(k.split("_")[1], 0) + 1
            for k, m in sorted(comparable.items()):
                low_ctr = med_ctr is not None and m["link_ctr_pct"] is not None and m["link_ctr_pct"] < cfg.ctr_ratio * med_ctr
                cpr = m["cost_per_result_minor"]
                high_cost = (cpr is None and m["spend_minor"] > 0) or (
                    med_cpr is not None and cpr is not None and cpr > cfg.cpr_ratio * med_cpr)
                adset_key = k.split("_")[1]
                if low_ctr and high_cost and active_per_adset.get(adset_key, 0) > 1:
                    active_per_adset[adset_key] -= 1
                    recs.append(Recommendation(
                        id=f"rec_pause_{k}", rule="UNDERPERFORMING_AD", target_level="ad", target_key=k,
                        summary=f"Ad {k}: link CTR {m['link_ctr_pct']}% vs median {med_ctr}%, cost per result "
                                f"{format_inr(cpr)} vs median {format_inr(None if med_cpr is None else int(med_cpr))}. "
                                "Pause it and test the next approved variant.",
                        evidence={"ad": m, "median_link_ctr_pct": med_ctr, "median_cpr_minor": med_cpr},
                        change={"action": "pause_ad"}, risk="low"))

        # 4. Creative fatigue
        freq = total.get("frequency")
        if freq is not None and freq > cfg.fatigue_frequency:
            recs.append(Recommendation(
                id="rec_fatigue_campaign", rule="CREATIVE_FATIGUE", target_level="campaign", target_key="c",
                summary=f"People are seeing the ads {freq} times on average. Refresh creatives "
                        "(new variants go through Creative -> Compliance -> owner approval).",
                evidence={"frequency": freq}, change={"action": "none"}, risk="low", requires_approval=False))

        # 5. Budget reallocation between ad sets (total unchanged)
        eligible = {k: m for k, m in adsets.items()
                    if m["results"] >= cfg.min_results_per_adset and m["cost_per_result_minor"]}
        if len(eligible) >= 2 and len(dep.adset_ids) == len(adsets):
            best = min(eligible, key=lambda k: eligible[k]["cost_per_result_minor"])
            worst = max(eligible, key=lambda k: eligible[k]["cost_per_result_minor"])
            if eligible[worst]["cost_per_result_minor"] > cfg.budget_gap_ratio * eligible[best]["cost_per_result_minor"]:
                current = {a.key: a.lifetime_budget_minor for a in strategy.ad_sets}
                remaining_worst = current[worst] - adsets[worst]["spend_minor"]
                move = remaining_worst * cfg.max_shift_bp // 10000
                if move > 0:
                    new = dict(current)
                    new[worst] -= move
                    new[best] += move
                    recs.append(Recommendation(
                        id=f"rec_shift_{worst}_to_{best}", rule="BUDGET_REALLOCATION", target_level="adset",
                        target_key=worst,
                        summary=f"Move {format_inr(move)} from {worst} (cost/result "
                                f"{format_inr(eligible[worst]['cost_per_result_minor'])}) to {best} "
                                f"({format_inr(eligible[best]['cost_per_result_minor'])}). Total budget unchanged.",
                        evidence={"best": eligible[best], "worst": eligible[worst]},
                        change={"action": "shift_budget", "lifetime_budgets_minor": new}, risk="medium"))
        return recs
