"""Build ads/index.html, a local review page covering every client in ads/.

Usage: review.py
"""
import json
from datetime import date
from html import escape as e
from pathlib import Path

ADS = Path(__file__).resolve().parents[4] / "ads"

CSS = """
:root { color-scheme: light dark; --bg:#f7f5f1; --card:#fff; --ink:#1f1b18; --muted:#6c645c; --line:#e3ddd4; --warn:#8a3b12; --warnbg:#fbeee3; }
@media (prefers-color-scheme: dark) { :root { --bg:#16140f; --card:#211e18; --ink:#f2ede4; --muted:#a79e92; --line:#3a352c; --warn:#f3b58a; --warnbg:#3a2415; } }
* { box-sizing: border-box; }
body { margin: 0; background: var(--bg); color: var(--ink); font: 16px/1.5 "Segoe UI", sans-serif; }
main { max-width: 1120px; margin: auto; padding: 32px 16px 80px; }
h1 { font-size: 30px; margin: 0 0 4px; } h2 { font-size: 24px; margin: 48px 0 6px; } h3 { font-size: 18px; margin: 0 0 4px; }
p { margin: 0 0 12px; } .muted { color: var(--muted); }
.notice { background: var(--warnbg); color: var(--warn); border-radius: 8px; padding: 12px 16px; margin: 12px 0; }
.notice ul { margin: 6px 0 0; padding-left: 20px; }
.ad { background: var(--card); border: 1px solid var(--line); border-radius: 12px; padding: 20px; margin: 16px 0; }
.media { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 12px; margin: 14px 0; align-items: start; }
.media figure { margin: 0; } .media img, .media video { width: 100%; display: block; border-radius: 6px; }
figcaption { font-size: 13px; color: var(--muted); margin-top: 4px; }
dl { display: grid; grid-template-columns: 150px 1fr; gap: 6px 14px; margin: 12px 0; } dt { color: var(--muted); font-size: 14px; } dd { margin: 0; }
.scroll { overflow-x: auto; } table { border-collapse: collapse; width: 100%; font-size: 14px; }
th, td { text-align: left; padding: 7px 8px; border-top: 1px solid var(--line); vertical-align: top; }
th { color: var(--muted); font-weight: 600; border-top: 0; }
.badge { display: inline-block; font-size: 13px; font-weight: 600; border-radius: 999px; padding: 2px 10px; margin-left: 8px; vertical-align: 2px; }
.badge.on { background: #dff3e4; color: #1d6b35; } .badge.off { background: var(--line); color: var(--muted); }
@media (prefers-color-scheme: dark) { .badge.on { background: #1e3b26; color: #9fe0b0; } }
details { margin-top: 10px; } summary { cursor: pointer; font-weight: 600; }
@media (max-width: 560px) { dl { grid-template-columns: 1fr; gap: 2px; } dd { margin-bottom: 8px; } }
"""


def load(folder, name):
    return json.loads((folder / name).read_text(encoding="utf-8"))


def items(values):
    return "<ul>" + "".join(f"<li>{e(v)}</li>" for v in values) + "</ul>"


def campaign_badge(folder, angle_id):
    """In campaign / Not included, from the include switches in 7_campaign.json."""
    path = folder / "7_campaign.json"
    if not path.exists():
        return ""
    on = [a for a in load(folder, "7_campaign.json")["ads"] if a["angle"] == angle_id and a.get("include") is True]
    if not on:
        return '<span class="badge off">Not included</span>'
    return f'<span class="badge on">In campaign: {e(" and ".join(a["format"] for a in on))}</span>'


def ad_html(folder, angle, ad):
    copy = ad["copy"]
    rows = "".join(
        f"<tr><td>{e(r['sec'])}s</td><td>{e(r['on_screen'])}</td><td>{e(r['voiceover'])}</td></tr>"
        for r in ad["video"])
    base = f"{folder.name}/"
    return f"""
<section class="ad">
  <h3>{e(angle['name'])}{campaign_badge(folder, angle['id'])}</h3>
  <p class="muted">For: {e(angle['audience'])}. {e(angle['insight'])}</p>
  <div class="media">
    <figure><img loading="lazy" src="{base}images/{ad['id']}_1x1.png" alt="Feed image ad: {e(angle['name'])}"><figcaption>Image, 1:1 feed</figcaption></figure>
    <figure><img loading="lazy" src="{base}images/{ad['id']}_9x16.png" alt="Stories image ad: {e(angle['name'])}"><figcaption>Image, 9:16 Stories</figcaption></figure>
    <figure><video controls preload="metadata" src="{base}videos/{ad['id']}_9x16.mp4"></video><figcaption>Video, 9:16, Hinglish voiceover and soft music (draft AI voice)</figcaption></figure>
  </div>
  <dl>
    <dt>Primary text</dt><dd>{e(copy['primary_text'])}</dd>
    <dt>Hinglish version</dt><dd>{e(copy['primary_text_alt_language'])}</dd>
    <dt>Headline</dt><dd>{e(copy['headline'])}</dd>
    <dt>Description</dt><dd>{e(copy['description'])}</dd>
    <dt>Button</dt><dd>{e(copy['cta_button'])}</dd>
  </dl>
  <details><summary>Video script and voiceover</summary>
    <div class="scroll"><table><tr><th>Time</th><th>On screen</th><th>Voiceover</th></tr>{rows}</table></div>
  </details>
</section>"""


def campaign_html(folder):
    plan_path = folder / "7_campaign.json"
    if not plan_path.exists():
        return ""
    plan = load(folder, "7_campaign.json")
    approval = load(folder, "approval.json") if (folder / "approval.json").exists() else {}
    days = (date.fromisoformat(plan["end_date"]) - date.fromisoformat(plan["start_date"])).days + 1
    reasons = "".join(f"<dt>{'Why these' if k.endswith('s') else 'Why this'} {e(k)}</dt><dd>{e(v)}</dd>" for k, v in plan["reasoning"].items())
    state = "Approved by " + e(approval["approved_by"]) if approval.get("approved") is True else "Not approved yet"
    return f"""
<section class="ad">
  <h3>Proposed Meta campaign: {e(plan['campaign_name'])}</h3>
  <p class="muted">{state}. Nothing has been sent to Meta unless someone ran the launch command.</p>
  <dl>
    <dt>Goal</dt><dd>{e(plan['goal'].title())}</dd>
    <dt>Budget</dt><dd>Rs {plan['daily_budget_inr']:,} a day for {days} days, Rs {plan['daily_budget_inr'] * days:,} at most</dd>
    <dt>Dates</dt><dd>{e(plan['start_date'])} to {e(plan['end_date'])}</dd>
    <dt>Area and ages</dt><dd>{plan['radius_km']} km around the business, ages {plan['age_min']}-{plan['age_max']}</dd>
    <dt>Ads</dt><dd>{sum(a.get('include') is True for a in plan['ads'])} switched on, {sum(a.get('include') is not True for a in plan['ads'])} switched off</dd>
    {reasons}
  </dl>
  <details><summary>How to judge the results</summary>{items(plan['how_to_judge'])}</details>
</section>"""


def client_html(folder):
    brief = load(folder, "1_brief.json")
    angles = load(folder, "2_angles.json")
    scripts = {a["id"]: a for a in load(folder, "3_scripts.json")["ads"]}
    compliance = load(folder, "5_compliance.json")
    ads = "".join(ad_html(folder, a, scripts[a["id"]]) for a in angles["angles"])
    rejected = "".join(f"<tr><td>{e(r['idea'])}</td><td>{e(r['why'])}</td></tr>" for r in angles["rejected"])
    banned = "".join(f"<tr><td>{e(b['claim'])}</td><td>{e(b['why'])}</td></tr>" for b in brief["banned_claims"])
    return f"""
<h2>{e(brief['client'])}</h2>
<p class="muted">Sources: {e('; '.join(brief['sources_used']))}</p>
<div class="notice"><strong>Needed before these can run:</strong>{items(compliance['owner_must_confirm_before_running'])}</div>
{ads}
{campaign_html(folder)}
<details><summary>Claims kept out of the ads</summary><div class="scroll"><table><tr><th>Claim</th><th>Why</th></tr>{banned}</table></div></details>
<details><summary>Ideas rejected</summary><div class="scroll"><table><tr><th>Idea</th><th>Why</th></tr>{rejected}</table></div></details>
"""


def main():
    clients = sorted(p for p in ADS.iterdir() if (p / "5_compliance.json").exists())
    body = "".join(client_html(c) for c in clients)
    (ADS / "index.html").write_text(f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>BizBhAI Ad Review</title><style>{CSS}</style></head>
<body><main><h1>BizBhAI ad review</h1>
<p class="muted">Draft ads for internal review. None are approved to run.</p>{body}</main></body></html>
""", encoding="utf-8")
    print(ADS / "index.html")


if __name__ == "__main__":
    main()
