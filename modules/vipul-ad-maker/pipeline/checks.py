"""Pass/fail checks for one ad. Each check returns {"name", "ok", "why"}."""
import os
import re

import imageio_ffmpeg

# Max characters per field, measured against what fits in the v4 video scenes.
# kick (34) and tail (28) are the longest lines that rendered cleanly in v4.
LIMITS = {"kick": 34, "b1": 10, "b2": 10, "big": 12, "tail": 28, "foot": 22, "lines": 26, "h1": 26, "h2_lines": 26,
          "items": 40, "big1": 16, "big2": 10, "h2": 16, "sub": 34, "button": 30}
MIN_VOICE_DB, MAX_CLIPPED = -40.0, 0.001
IMAGE_LIMITS = {"head": 30, "sub": 90}
# English words match whole words (with common endings); Hindi words and symbols match anywhere.
BLOCKED = [r"₹", r"\brs\.", r"%", r"\bguarantee", r"\bcur(e|es|ed|ing)\b", r"\blose weight", r"\bbest in\b",
           r"\bno\. ?1\b", r"#1", r"\bfree\b", r"\btestimonial", "गारंटी", "मुफ़्त", "मुफ्त", "फ्री", "इलाज"]
TEXT_FIELDS = ["kick", "b1", "b2", "big", "tail", "foot", "big1", "big2", "h2", "sub", "button"]
LIST_FIELDS = ["lines", "h1", "items", "voice"]
IMAGE_FIELDS = ["head", "sub", "cta", "tag", "primary", "headline", "desc"]


def _r(name, ok, why="", note=False):
    r = {"name": name, "ok": bool(ok), "why": why}
    if note:
        r["note"] = True  # information for people, not a pass/fail
    return r


def _plain(t):
    return t.replace("{", "").replace("}", "")


def _texts(script):
    for sc in script["scenes"]:
        for f in TEXT_FIELDS:
            if isinstance(sc.get(f), str):
                yield sc[f]
        for f in LIST_FIELDS:
            if isinstance(sc.get(f), list):
                yield from sc[f]
        if sc["type"] == "chat":
            yield from sc.get("h2", [])
            yield from (m[1] for m in sc.get("messages", []))
    for f in IMAGE_FIELDS:
        if script.get("image", {}).get(f):
            yield script["image"][f]


def _limits(script):
    bad = []
    for i, sc in enumerate(script["scenes"], 1):
        for f, mx in LIMITS.items():
            if f == "h2_lines":
                continue
            v = sc.get(f)
            if f == "h2" and isinstance(v, list):
                vals, mx = v, LIMITS["h2_lines"]
            elif isinstance(v, list):
                vals = v
            elif isinstance(v, str):
                vals = [v]
            else:
                continue
            for x in vals:
                if len(_plain(x)) > mx:
                    bad.append(f"scene {i} {f} '{_plain(x)}' is {len(_plain(x))} > {mx}")
    for f, mx in IMAGE_LIMITS.items():
        v = script.get("image", {}).get(f)
        if v and len(v) > mx:
            bad.append(f"image {f} is {len(v)} > {mx}")
    return bad


def _blocked(text):
    low = text.lower()
    for pat in BLOCKED:
        m = re.search(pat, low)
        if m:
            return m.group(0)
    return None


def run_checks(client, script, out):
    res = []
    facts = client.facts
    miss = [c for c in script["claims"] if c not in facts["claims"]]
    res.append(_r("claims_in_facts", not miss, "not in facts.json: " + "; ".join(miss) if miss else "all claims approved"))
    approved_text = set(facts["claims"]) | set(facts.get("approved_text", []))
    shown = [x for sc in script["scenes"] if sc["type"] == "pills" for x in sc["items"]]
    if script.get("image", {}).get("tag"):
        shown.append(script["image"]["tag"])
    badv = [x for x in shown if x not in approved_text]
    res.append(_r("visible_claims", not badv, "not approved word for word in facts.json: " + "; ".join(badv) if badv
                  else "every proof line on screen is approved"))
    photos = [sc["photo"] for sc in script["scenes"] if sc.get("photo")]
    if script.get("image", {}).get("photo"):
        photos.append(script["image"]["photo"])
    missp = sorted({p for p in photos if p not in facts["photos"]})
    res.append(_r("photos_in_facts", not missp, "not cleared in facts.json: " + ", ".join(missp) if missp else "all photos cleared"))
    bad = _limits(script)
    res.append(_r("text_limits", not bad, "; ".join(bad) if bad else "all text fits"))
    hits = sorted({f"'{w}' in '{t}'" for t in _texts(script) for w in [_blocked(t)] if w})
    res.append(_r("blocked_words", not hits, "; ".join(hits) if hits else "no blocked words"))
    v = out.get("video")
    if v and os.path.exists(v):
        _, secs = imageio_ffmpeg.count_frames_and_secs(v)
        res.append(_r("video_length", abs(secs - out["total"]) <= 0.5, f"video {secs:.2f} s, voice plan {out['total']:.2f} s"))
    elif out.get("video") is not None or out.get("expect_video"):
        res.append(_r("video_length", False, "video missing"))
    st = out.get("voice_stats")
    if st:
        # voice_rms_db is the level Kokoro produced before normalising: near-silent speech fails here.
        ok = st["voice_rms_db"] > MIN_VOICE_DB and st.get("clipped", 0.0) < MAX_CLIPPED
        res.append(_r("voice_level", ok, f"raw voice {st['voice_rms_db']:.1f} dBFS (min {MIN_VOICE_DB}), "
                                         f"clipped {100 * st.get('clipped', 0.0):.2f}% (max {100 * MAX_CLIPPED:.1f}%)"))
    if script.get("language") == "hi" or script.get("lang") == "hi":
        res.append(_r("hindi_review", True, "Native speaker must check Hindi voice and text", note=True))
    if out.get("error"):
        res.append(_r("step_error", False, out["error"]))
    return res
