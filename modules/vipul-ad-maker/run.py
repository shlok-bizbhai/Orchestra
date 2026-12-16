"""One command for the ad run.

usage:   python run.py <client> [--ad A,B] [--only voice|video|images|checks]
example: python run.py example-studio

Reads clients/<client>/scripts.json, facts.json and brand.json and, for every script with status "approved-script",
makes the voice, the 9:16 video and the feed/story images, then checks them. Everything goes to a new folder
clients/<client>/run/<date-time>/ with review.html for the team. Nothing is posted or published: the team picks
the best ads and the owner approves them before anything goes live.
"""
import argparse
import datetime
import os
import sys
import traceback

from pipeline import audio, checks, images, report, timeline, video, voice
from pipeline.client import ROOT, ClientError, approved, load_client

STEPS = ["voice", "video", "images", "checks"]


def _run_dir(client):
    base = os.path.join(client.dir, "run", datetime.datetime.now().strftime("%Y-%m-%d-%H%M"))
    d, n = base, 2
    while os.path.exists(d):
        d, n = f"{base}-{n}", n + 1
    os.makedirs(d)
    return d


def _save_voice(d, script, lines, tl):
    """voice.wav (voice only, 24 kHz) and voice.json (each line's scene, text, start and length)."""
    import json

    import numpy as np
    import soundfile as sf
    n = int(round(tl.total * voice.SR))
    buf, meta = np.zeros(n), []
    for si, (sc, arrs, starts) in enumerate(zip(script["scenes"], lines, tl.line_starts), 1):
        for text, a, st in zip(sc["voice"], arrs, starts):
            i0 = int(st * voice.SR)
            seg = a[: max(0, n - i0)]
            buf[i0:i0 + len(seg)] += seg
            meta.append({"scene": si, "text": text, "start": st, "dur": round(len(a) / voice.SR, 3)})
    sf.write(os.path.join(d, "voice.wav"), np.clip(buf, -0.98, 0.98), voice.SR)
    with open(os.path.join(d, "voice.json"), "w", encoding="utf-8") as f:
        json.dump({"id": script["id"], "voice": script["voice"], "total": tl.total, "lines": meta}, f, ensure_ascii=False, indent=1)


def _one(client, script, d, only, engine, renderer):
    out = {"voice_stats": None, "video": None, "total": 0.0, "images": [], "error": None}
    try:
        if only != "checks" and only != "images":
            lines = [voice.synth_lines(sc["voice"], script["voice"], script["lang"], script.get("speed", 1.0), engine=engine)
                     for sc in script["scenes"]]
            tl = timeline.plan([sc["type"] for sc in script["scenes"]], [[len(a) / voice.SR for a in x] for x in lines])
            out["total"] = tl.total
            _save_voice(d, script, lines, tl)
            wav = os.path.join(d, "audio-mix.wav")
            out["voice_stats"] = audio.mix(lines, tl, [sc["type"] for sc in script["scenes"]], script.get("seed", 0), wav)
            if only in (None, "video"):
                out["expect_video"] = True
                proj = video.build_project(client, script, tl, os.path.join(d, "project"))
                dst = os.path.join(d, "video-9x16.mp4")
                renderer(proj, wav, dst)
                out["video"] = dst
        if only in (None, "images"):
            out["images"] = images.make_images(client, script, d)
    except Exception as e:  # one ad failing must not stop the others
        out["error"] = f"{type(e).__name__}: {e}"
        traceback.print_exc()
    return out


def run(client_name, ads=None, only=None, root=ROOT, engine=None, renderer=None):
    client = load_client(client_name, root=root)
    renderer = renderer or video.render
    ok_ids = [s["id"] for s in approved(client)]
    if ads:
        all_ids = [s["id"] for s in client.scripts]
        unknown = [a for a in ads if a not in all_ids]
        unapproved = [a for a in ads if a in all_ids and a not in ok_ids]
        if unknown or unapproved:
            raise ValueError("cannot run " + "; ".join(
                ([f"unknown id(s) {', '.join(unknown)}"] if unknown else []) +
                ([f"not approved-script: {', '.join(unapproved)}"] if unapproved else [])) + f". Approved ids: {', '.join(ok_ids)}")
    rd = _run_dir(client)
    scripts = [s for s in approved(client) if not ads or s["id"] in ads]
    results, outs = {}, {}
    for s in scripts:
        d = os.path.join(rd, s["id"])
        os.makedirs(d)
        print(f"[{s['id']}] making ...", flush=True)
        out = _one(client, s, d, only, engine, renderer)
        try:
            results[s["id"]] = checks.run_checks(client, s, out)
        except Exception as e:  # a crash while checking fails this ad only
            traceback.print_exc()
            results[s["id"]] = [{"name": "step_error", "ok": False, "why": f"checks crashed: {type(e).__name__}: {e}"}]
        outs[s["id"]] = out
        bad = [r["name"] for r in results[s["id"]] if not r["ok"]]
        print(f"[{s['id']}] {'PASS' if not bad else 'FAIL: ' + ', '.join(bad)}"
              + (f"  ({out['total']:.1f} s)" if out["total"] else "")
              + ("  (text checks only, no media made)" if only == "checks" else ""), flush=True)
    report.write_report(rd, results, client, scripts, outs, only=only)
    return rd


def main(argv=None):
    p = argparse.ArgumentParser(description="Make draft ads for one client from its scripts.json.")
    p.add_argument("client")
    p.add_argument("--ad", help="comma-separated script ids, e.g. A,B")
    p.add_argument("--only", choices=STEPS)
    a = p.parse_args(argv)
    try:
        rd = run(a.client, ads=a.ad.split(",") if a.ad else None, only=a.only)
    except (ValueError, ClientError) as e:
        print("error:", e)
        return 2
    print("review:", os.path.join(rd, "review.html"))
    import json
    res = json.load(open(os.path.join(rd, "checks.json"), encoding="utf-8"))
    return 0 if all(r["ok"] for v in res.values() for r in v) else 1


if __name__ == "__main__":
    sys.exit(main())
