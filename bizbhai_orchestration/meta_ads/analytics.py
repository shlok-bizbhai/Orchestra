"""Agent F — Performance Analytics.

Code computes every number. Each metric carries a basis:
  measured  = counted by Meta (impressions, clicks, spend, results)
  estimated = estimated by Meta (reach, and therefore frequency)
  derived   = this module's arithmetic on measured values (CTR, CPC, CPM, cost per result)
Claude (optional) writes the plain-language summary. Any number in it that is not in the computed
report is rejected and a deterministic summary is used instead.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from statistics import median

from .llm import LLM, LLMError, check_narrative_numbers, check_narrative_promises
from .meta_client import MetaGraphClient
from .models import CampaignStrategy, Deployment, format_inr

INSIGHTS_FIELDS = ["campaign_id", "adset_id", "ad_id", "ad_name", "impressions", "reach", "frequency",
                   "clicks", "inline_link_clicks", "spend", "actions", "date_start", "date_stop"]

RESULT_ACTION_TYPES = {
    "conversations_started": ["onsite_conversion.messaging_conversation_started_7d"],
    "leads": ["lead", "onsite_conversion.lead_grouped"],
    "landing_page_views": ["landing_page_view"],
    "reach": [],
}

GLOSSARY = {
    "impressions": ("Times the ad was shown on screen.", "measured"),
    "reach": ("People who saw the ad at least once (Meta estimate).", "estimated"),
    "frequency": ("Average times each person saw the ad (impressions / reach).", "estimated"),
    "link_clicks": ("Clicks that went to WhatsApp, the form or the website.", "measured"),
    "link_ctr": ("Link clicks / impressions.", "derived"),
    "cpc": ("Spend / link clicks.", "derived"),
    "cpm": ("Spend / impressions x 1,000.", "derived"),
    "results": ("The campaign's goal action (e.g. WhatsApp chats started, leads).", "measured"),
    "cost_per_result": ("Spend / results.", "derived"),
    "spend": ("Amount charged by Meta in the period.", "measured"),
}


@dataclass
class Metrics:
    impressions: int = 0
    reach: int = 0
    link_clicks: int = 0
    clicks: int = 0
    results: int = 0
    spend_minor: int = 0
    frequency: float | None = None

    @property
    def link_ctr(self) -> float | None:
        return self.link_clicks / self.impressions if self.impressions else None

    @property
    def cpc_minor(self) -> int | None:
        return round(self.spend_minor / self.link_clicks) if self.link_clicks else None

    @property
    def cpm_minor(self) -> int | None:
        return round(self.spend_minor * 1000 / self.impressions) if self.impressions else None

    @property
    def cost_per_result_minor(self) -> int | None:
        return round(self.spend_minor / self.results) if self.results else None

    def as_dict(self) -> dict:
        return {
            "impressions": self.impressions, "reach": self.reach, "frequency": self.frequency,
            "link_clicks": self.link_clicks, "results": self.results, "spend_minor": self.spend_minor,
            "link_ctr_pct": None if self.link_ctr is None else round(self.link_ctr * 100, 2),
            "cpc_minor": self.cpc_minor, "cpm_minor": self.cpm_minor,
            "cost_per_result_minor": self.cost_per_result_minor,
        }


def metrics_from_row(row: dict, result_kpi: str) -> Metrics:
    """Meta returns numbers as strings; spend is in currency units (e.g. "123.45"), converted to minor units."""
    action_types = RESULT_ACTION_TYPES.get(result_kpi, [])
    results = sum(int(float(a.get("value", 0))) for a in row.get("actions", []) or []
                  if a.get("action_type") in action_types)
    if result_kpi == "reach":
        results = int(row.get("reach", 0) or 0)
    freq = row.get("frequency")
    return Metrics(
        impressions=int(row.get("impressions", 0) or 0), reach=int(row.get("reach", 0) or 0),
        clicks=int(row.get("clicks", 0) or 0), link_clicks=int(row.get("inline_link_clicks", 0) or 0),
        results=results, spend_minor=round(float(row.get("spend", 0) or 0) * 100),
        frequency=round(float(freq), 2) if freq not in (None, "") else None,
    )


def add(a: Metrics, b: Metrics) -> Metrics:
    # Reach and frequency cannot be added across ads (people overlap) -> left for campaign-level rows.
    return Metrics(a.impressions + b.impressions, 0, a.link_clicks + b.link_clicks, a.clicks + b.clicks,
                   a.results + b.results, a.spend_minor + b.spend_minor, None)


class AnalyticsAgent:
    def __init__(self, client: MetaGraphClient | None, llm: LLM | None = None, min_impressions_to_compare: int = 1000):
        self.client, self.llm = client, llm
        self.min_impressions = min_impressions_to_compare

    def fetch(self, dep: Deployment, since: str, until: str) -> tuple[list[dict], list[dict]]:
        common = {"fields": INSIGHTS_FIELDS, "time_range": {"since": since, "until": until}}
        campaign_rows = self.client.get(f"{dep.campaign_id}/insights", dict(common, level="campaign")).get("data", [])
        ad_rows = self.client.get(f"{dep.campaign_id}/insights", dict(common, level="ad")).get("data", [])
        return campaign_rows, ad_rows

    def build_report(self, dep: Deployment, strategy: CampaignStrategy, campaign_rows: list[dict],
                     ad_rows: list[dict], since: str, until: str, data_source: str | None = None) -> dict:
        """data_source labels where the numbers came from; defaults to 'SIMULATED' when the client uses the
        fake transport, so simulated figures can never be presented as real campaign performance."""
        if data_source is None:
            simulated = getattr(getattr(self.client, "transport", None), "simulated", False)
            data_source = "SIMULATED (synthetic insights, not real campaign performance)" if simulated \
                else "Meta Insights API"
        result_kpi = strategy.kpis[0].name
        node_by_ad_id = {v: k for k, v in dep.ad_ids.items()}
        adset_by_node = {k: k.split("_")[1] for k in dep.ad_ids}           # "ad_as1_v2" -> "as1"

        total = Metrics()
        for r in campaign_rows:
            m = metrics_from_row(r, result_kpi)
            total = Metrics(total.impressions + m.impressions, total.reach + m.reach,
                            total.link_clicks + m.link_clicks, total.clicks + m.clicks,
                            total.results + m.results, total.spend_minor + m.spend_minor,
                            m.frequency if len(campaign_rows) == 1 else None)

        per_ad: dict[str, Metrics] = {}
        per_adset: dict[str, Metrics] = {}
        for r in ad_rows:
            node = node_by_ad_id.get(str(r.get("ad_id")))
            if node is None:
                continue                                     # not ours: ignore, never report other objects
            m = metrics_from_row(r, result_kpi)
            per_ad[node] = add(per_ad.get(node, Metrics()), m) if node in per_ad else m
            ks = adset_by_node[node]
            per_adset[ks] = add(per_adset.get(ks, Metrics()), m)

        comparable = {k: m for k, m in per_ad.items() if m.impressions >= self.min_impressions}
        ranking = sorted(comparable, key=lambda k: (comparable[k].cost_per_result_minor is None,
                                                    comparable[k].cost_per_result_minor or 0))
        report = {
            "data_source": data_source,
            "tenant_id": dep.tenant_id, "campaign_id": dep.campaign_id, "period": {"since": since, "until": until},
            "result_kpi": result_kpi,
            "budget": {"lifetime_total_minor": dep.lifetime_budget_total_minor,
                       "spent_minor": total.spend_minor,
                       "spent_pct": round(100 * total.spend_minor / dep.lifetime_budget_total_minor, 1)
                       if dep.lifetime_budget_total_minor else None},
            "total": total.as_dict(),
            "ad_sets": {k: m.as_dict() for k, m in per_adset.items()},
            "ads": {k: m.as_dict() for k, m in per_ad.items()},
            "ranking_by_cost_per_result": ranking,
            "not_enough_data": sorted(set(per_ad) - set(comparable)),
            "glossary": {k: {"meaning": v[0], "basis": v[1]} for k, v in GLOSSARY.items()},
            "disclaimer": "Results depend on the offer, location, season and budget. Reach and frequency are Meta "
                          "estimates. No outcome is guaranteed.",
        }
        report["summary"] = self._summary(report)
        return report

    # ---------------------------------------------------------------- narrative
    def _deterministic_summary(self, r: dict) -> str:
        t = r["total"]
        parts = [f"Spent {format_inr(t['spend_minor'])} of {format_inr(r['budget']['lifetime_total_minor'])}.",
                 f"Ads were shown {t['impressions']:,} times to about {t['reach']:,} people (Meta estimate).",
                 f"{t['link_clicks']:,} link clicks and {t['results']:,} results ({r['result_kpi'].replace('_', ' ')})."]
        if t["cost_per_result_minor"] is not None:
            parts.append(f"Cost per result: {format_inr(t['cost_per_result_minor'])}.")
        if r["ranking_by_cost_per_result"]:
            parts.append(f"Best ad so far: {r['ranking_by_cost_per_result'][0]}.")
        if r["not_enough_data"]:
            parts.append(f"{len(r['not_enough_data'])} ad(s) do not have enough data to compare yet.")
        return " ".join(parts)

    def _summary(self, r: dict) -> dict:
        fallback = {"text": self._deterministic_summary(r), "source": "code"}
        if self.llm is None:
            return fallback
        allowed = _all_numbers(r)
        try:
            out = self.llm.generate_json(
                task="report_summary", effort="low",
                system="Summarise this Meta ads report for a small-business owner in India in 3-5 short sentences. "
                       "Use only numbers that appear in the data, exactly as written (rupee amounts are given in "
                       "paise as *_minor; you may divide by 100). Say which figures are Meta estimates. "
                       "Do not promise future results.",
                prompt=json.dumps({k: r[k] for k in ("period", "result_kpi", "budget", "total", "ad_sets",
                                                     "ranking_by_cost_per_result", "not_enough_data")}),
                schema={"type": "object", "properties": {"text": {"type": "string"}},
                        "required": ["text"], "additionalProperties": False})
        except LLMError:
            return fallback
        bad = check_narrative_numbers(out["text"], allowed)
        promises = check_narrative_promises(out["text"])
        if bad or promises:
            return dict(fallback, rejected_llm_text=out["text"], unknown_numbers=bad, promises=promises)
        return {"text": out["text"], "source": "ai_generated"}


def _all_numbers(obj) -> set[str]:
    out: set[str] = set()

    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                walk(v)
                if k.endswith("_minor") and isinstance(v, int):      # allow rupee form of paise values
                    out.add(str(v // 100))
                    out.add(f"{v / 100:.2f}")
        elif isinstance(o, list):
            for v in o:
                walk(v)
        elif isinstance(o, bool):
            return
        elif isinstance(o, (int, float)):
            out.add(str(o))
            if isinstance(o, float) and o.is_integer():
                out.add(str(int(o)))
        elif isinstance(o, str):
            # Only whole numeric strings and ISO dates count. Digits inside identifiers ("ad_as1_v3") or prose
            # must not whitelist numbers, or an invented "3X" would pass the check.
            s = o.strip().replace(",", "")
            if re.fullmatch(r"\d+(?:\.\d+)?", s):
                out.add(s)
            elif re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
                y, m, d = s.split("-")
                out.update({y, m, d, str(int(m)), str(int(d))})
    walk(obj)
    return out


def median_or_none(values):
    vals = [v for v in values if v is not None]
    return median(vals) if vals else None
