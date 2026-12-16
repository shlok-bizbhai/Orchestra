"""review.html, checks.json and contact-sheet.png for one run."""
import datetime
import html
import json
import os
import subprocess

import imageio_ffmpeg
from PIL import Image


def _rel(path, base):
    return os.path.relpath(path, base).replace("\\", "/")


def _contact_sheet(rd, outs):
    tiles = []
    for k, out in outs.items():
        if out.get("error"):
            continue
        if out.get("video") and os.path.exists(out["video"]):
            fr = os.path.join(rd, k, "frame-1s.png")
            subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-loglevel", "error", "-y", "-ss", "1", "-i", out["video"],
                            "-frames:v", "1", fr], capture_output=True)
            if os.path.exists(fr):
                tiles.append(Image.open(fr).convert("RGB"))
        for f in out.get("images", [])[:1]:
            tiles.append(Image.open(f).convert("RGB"))
    H, pad = 480, 12
    tiles = [t.resize((max(1, round(t.width * H / t.height)), H)) for t in tiles]
    w = sum(t.width for t in tiles) + pad * (len(tiles) + 1) if tiles else 400
    sheet = Image.new("RGB", (w, H + 2 * pad), (230, 230, 230))
    x = pad
    for t in tiles:
        sheet.paste(t, (x, pad))
        x += t.width + pad
    sheet.save(os.path.join(rd, "contact-sheet.png"))


def write_report(rd, results, client, scripts=(), outs=None, only=None):
    outs = outs or {}
    only_note = ('<p class="note"><b>Text checks only.</b> This run made no voice, video or images, so PASS covers '
                 'claims, photos, text limits and blocked words only.</p>') if only == "checks" else ""
    with open(os.path.join(rd, "checks.json"), "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=1)
    try:
        _contact_sheet(rd, outs)
    except Exception as e:  # the review page matters more than the sheet
        print("contact sheet skipped:", e)
    e = lambda t: html.escape(str(t))
    names = {s["id"]: s.get("name", s["id"]) for s in scripts}
    parts = []
    for k, res in results.items():
        out = outs.get(k, {})
        ok = all(r["ok"] for r in res)
        media = ""
        if out.get("video") and os.path.exists(out["video"]):
            media += f'<video controls preload="metadata" src="{e(_rel(out["video"], rd))}"></video>'
        for im in out.get("images", []):
            media += f'<img src="{e(_rel(im, rd))}" alt="{e(os.path.basename(im))}">'
        lab = lambda r: ("note", "NOTE") if r.get("note") else (("ok", "PASS") if r["ok"] else ("bad", "FAIL"))
        rows = "".join(f'<tr class="{lab(r)[0]}"><td>{lab(r)[1]}</td><td>{e(r["name"])}</td><td>{e(r["why"])}</td></tr>' for r in res)
        parts.append(f'<section><h2>{e(k)}: {e(names.get(k, ""))} <span class="{"ok" if ok else "bad"}">{"PASS" if ok else "FAIL"}</span></h2>'
                     f'<div class="media">{media or "<p>No video or images in this run.</p>"}</div><table>{rows}</table></section>')
    doc = f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Ad review: {e(client.brand["name"])}</title>
<style>body{{font:16px/1.5 "Segoe UI",system-ui,sans-serif;margin:0 auto;max-width:1240px;padding:24px 16px;color:#111;background:#fff}}
h1{{margin:0 0 4px}}.note{{background:#fff4e6;padding:12px 16px;border-radius:8px}}section{{border-top:2px solid #111;margin-top:28px;padding-top:8px}}
.media{{display:flex;flex-wrap:wrap;gap:12px;align-items:flex-start}}video{{height:480px;max-width:100%}}img{{height:240px;max-width:100%}}
table{{border-collapse:collapse;width:100%;margin-top:12px;font-size:14px}}td{{border-bottom:1px solid #ddd;padding:6px 8px;vertical-align:top}}
.ok{{color:#0a6b2d;font-weight:600}}.note td:first-child{{color:#555;font-weight:600}}.bad{{color:#b3261e;font-weight:600}}</style></head><body>
<h1>Ad review: {e(client.brand["name"])}</h1><p>Run {e(os.path.basename(rd))}, made {e(datetime.datetime.now().strftime("%d %b %Y %H:%M"))}</p>
<p class="note">Draft. Choose the best ads, then send them to the owner for approval. Nothing here is published.</p>
{only_note}
<p><img src="contact-sheet.png" alt="Contact sheet" style="height:auto;width:100%"></p>
{"".join(parts)}</body></html>"""
    p = os.path.join(rd, "review.html")
    with open(p, "w", encoding="utf-8") as f:
        f.write(doc)
    return p
