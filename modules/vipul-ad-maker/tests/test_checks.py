import copy

import pytest

from pipeline.checks import run_checks
from pipeline.client import load_client
from tests._client import CLIENT

C = load_client(CLIENT)
OK_OUT = {"voice_stats": {"voice_rms_db": -19.0, "clipped": 0.0}, "video": None, "total": 15.0, "images": [], "error": None}


def _s(k):
    return copy.deepcopy([s for s in C.scripts if s["id"] == k][0])


def _get(res, name):
    return [r for r in res if r["name"] == name][0]


def test_claim_case_mismatch_fails():
    s = _s("A")
    s["claims"].append("led by an army veteran")
    assert not _get(run_checks(C, s, OK_OUT), "claims_in_facts")["ok"]


def test_unknown_photo_fails():
    s = _s("A")
    s["scenes"][0]["photo"] = "stock-smiling-team.jpg"
    r = _get(run_checks(C, s, OK_OUT), "photos_in_facts")
    assert not r["ok"] and "stock-smiling-team.jpg" in r["why"]


def test_text_limit_fails():
    s = _s("A")
    s["scenes"][0]["b1"] = "Overwhelming"
    assert not _get(run_checks(C, s, OK_OUT), "text_limits")["ok"]


def test_blocked_word_fails():
    s = _s("D")
    s["image"]["sub"] = "Guaranteed results"
    assert not _get(run_checks(C, s, OK_OUT), "blocked_words")["ok"]


def test_voice_level_fails_when_clipped():
    out = dict(OK_OUT, voice_stats={"voice_rms_db": -19.0, "clipped": 0.01})
    assert not _get(run_checks(C, _s("A"), out), "voice_level")["ok"]


def test_video_length(tmp_path):
    import subprocess

    import imageio_ffmpeg
    v = str(tmp_path / "v.mp4")
    subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-f", "lavfi", "-i", "color=c=black:s=108x192:d=15", v], capture_output=True)
    assert _get(run_checks(C, _s("A"), dict(OK_OUT, video=v, total=15.0)), "video_length")["ok"]
    assert not _get(run_checks(C, _s("A"), dict(OK_OUT, video=v, total=17.0)), "video_length")["ok"]


def test_hindi_note_and_step_error():
    res = run_checks(C, _s("CH"), dict(OK_OUT, error="render failed"))
    assert "Native speaker" in _get(res, "hindi_review")["why"]
    assert not _get(res, "step_error")["ok"]


@pytest.mark.parametrize("k", ["A", "B", "C", "CH", "D"])
def test_all_client_scripts_pass_static_checks(k):
    res = run_checks(C, _s(k), OK_OUT)
    for name in ("claims_in_facts", "photos_in_facts", "text_limits", "blocked_words"):
        assert _get(res, name)["ok"], _get(res, name)["why"]
