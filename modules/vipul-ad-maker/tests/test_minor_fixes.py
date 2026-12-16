"""Tests for the deferred minor findings M-1 to M-10."""
import copy
import json
import os
import shutil

import numpy as np
import pytest

from pipeline.checks import run_checks
from pipeline.client import ROOT, ClientError, load_client
from pipeline.timeline import plan
from tests._client import CLIENT

C = load_client(CLIENT)
OUT = {"voice_stats": {"voice_rms_db": -20.0, "clipped": 0.0}, "video": None, "total": 15.0, "images": [], "error": None}


def _s(k):
    return copy.deepcopy([s for s in C.scripts if s["id"] == k][0])


def _get(res, n):
    return [r for r in res if r["name"] == n][0]


# M-1
def test_hindi_note_is_a_note_not_a_pass(tmp_path):
    from pipeline.report import write_report
    r = _get(run_checks(C, _s("CH"), OUT), "hindi_review")
    assert r.get("note") is True
    p = write_report(str(tmp_path), {"CH": [r]}, C, [_s("CH")], {"CH": {}})
    h = open(p, encoding="utf-8").read()
    assert ">NOTE<" in h and ">PASS</td><td>hindi_review" not in h


# M-2
def test_chat_caption_swaps_when_second_line_starts(tmp_path):
    from pipeline.video import build_project
    s = _s("B")
    tl = plan([sc["type"] for sc in s["scenes"]], [[1.0], [1.6, 2.0], [1.5], [1.2]])
    proj = build_project(C, s, tl, str(tmp_path / "p"))
    h = open(os.path.join(proj, "index.html"), encoding="utf-8").read()
    swap = round(tl.line_starts[1][1] - 0.3, 2)
    assert f'tl.to("#s2 .h1 .w", {{opacity:0, y:-30, duration:0.3, stagger:0.02}}, {swap:.2f});' in h


# M-3
@pytest.mark.parametrize("k,word", [("C", "service"), ("CH", "सेवा")])
def test_phone_scene_voice_matches_its_text(k, word):
    phone = [sc for sc in _s(k)["scenes"] if sc["type"] == "phone"][0]
    assert any(word in v for v in phone["voice"])


# M-4
def test_mux_fades_in_only():
    from pipeline.video import mux_args
    a = " ".join(mux_args("v.mp4", "a.wav", "o.mp4"))
    assert "afade=t=in" in a and "afade=t=out" not in a


# M-5
def test_run_writes_spec_file_names(tmp_path):
    import run as runmod
    from tests.test_run import FakeVoice, fake_renderer
    shutil.copytree(f"{ROOT}/clients/{CLIENT}", tmp_path / "clients" / CLIENT)
    d = runmod.run(CLIENT, ads=["D"], root=str(tmp_path), engine=FakeVoice(), renderer=fake_renderer())
    files = set(os.listdir(os.path.join(d, "D")))
    assert {"voice.wav", "voice.json", "video-9x16.mp4", "feed-1080.png", "story-1080x1920.png"} <= files
    vj = json.load(open(os.path.join(d, "D", "voice.json"), encoding="utf-8"))
    assert vj["lines"][0]["text"] and "start" in vj["lines"][0] and "dur" in vj["lines"][0]
    assert not os.path.exists(os.path.join(d, "D", "project", "renders"))


# M-6
def test_only_checks_says_no_media(tmp_path, capsys):
    import run as runmod
    shutil.copytree(f"{ROOT}/clients/{CLIENT}", tmp_path / "clients" / CLIENT)
    d = runmod.run(CLIENT, ads=["A"], only="checks", root=str(tmp_path))
    assert "text checks only" in capsys.readouterr().out
    assert "Text checks only" in open(os.path.join(d, "review.html"), encoding="utf-8").read()


# M-7
@pytest.mark.parametrize("text,bad", [("Curated sessions", False), ("Yoga cures back pain", True),
                                      ("मुफ़्त सत्र", True), ("100% गारंटी", True), ("Freedom to move", False)])
def test_blocked_words(text, bad):
    s = _s("D")
    s["image"]["sub"] = text
    assert _get(run_checks(C, s, OUT), "blocked_words")["ok"] is (not bad)


# M-8
def test_attributes_are_escaped():
    from pipeline.video import scene_html
    sc = {"type": "pills", "photo": 'a"b.jpg', "pos": '1px"><script>x</script>', "items": ["Online or in person"]}
    h = scene_html(1, sc, 0, 3, C.brand)
    assert "<script>" not in h and 'a&quot;b.jpg' in h


# M-9
def test_package_json_has_no_publish(tmp_path):
    from pipeline.timeline import Timeline
    from pipeline.video import build_project
    proj = build_project(C, _s("D"), Timeline([0, 3, 6, 9, 12], [[0.35]] * 5, 15.0), str(tmp_path / "p"))
    assert "publish" not in json.load(open(os.path.join(proj, "package.json")))["scripts"]


# M-10
def test_missing_font_gives_clear_error(tmp_path):
    dst = tmp_path / "clients" / "x"
    shutil.copytree(f"{ROOT}/clients/{CLIENT}", dst)
    b = json.loads((dst / "brand.json").read_text(encoding="utf-8"))
    b["image_fonts"] = {"head": "C:/nope/missing.ttf"}
    (dst / "brand.json").write_text(json.dumps(b), encoding="utf-8")
    with pytest.raises(ClientError, match="missing.ttf"):
        load_client("x", root=str(tmp_path))


# M-10: animation library is local, not loaded from the internet
@pytest.mark.skipif(not os.path.exists(os.path.join(ROOT, "vendor", "gsap.min.js")), reason="vendor/gsap.min.js not downloaded")
def test_gsap_is_local(tmp_path):
    from pipeline.timeline import Timeline
    from pipeline.video import build_project
    proj = build_project(C, _s("D"), Timeline([0, 3, 6, 9, 12], [[0.35]] * 5, 15.0), str(tmp_path / "p"))
    h = open(os.path.join(proj, "index.html"), encoding="utf-8").read()
    assert "cdn.jsdelivr.net" not in h and 'src="assets/gsap.min.js"' in h
    assert os.path.getsize(os.path.join(proj, "assets", "gsap.min.js")) > 50000


def test_without_vendor_file_uses_cdn(tmp_path, monkeypatch):
    import pipeline.video as v
    from pipeline.timeline import Timeline
    monkeypatch.setattr(v, "GSAP", str(tmp_path / "missing.js"))
    proj = v.build_project(C, _s("D"), Timeline([0, 3, 6, 9, 12], [[0.35]] * 5, 15.0), str(tmp_path / "p"))
    assert v.GSAP_CDN in open(os.path.join(proj, "index.html"), encoding="utf-8").read()
