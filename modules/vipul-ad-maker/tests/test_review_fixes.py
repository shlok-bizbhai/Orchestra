"""Tests for the final-review findings I-1 to I-6."""
import copy
import json
import os
import shutil
import subprocess
import sys

import numpy as np
import pytest

from pipeline.client import ROOT, ClientError, load_client
from pipeline.checks import run_checks
from pipeline.timeline import Timeline
from pipeline.voice import SR
from tests._client import CLIENT

C = load_client(CLIENT)
OUT = {"voice_stats": {"voice_rms_db": -25.0, "clipped": 0.0}, "video": None, "total": 15.0, "images": [], "error": None}


def _s(k):
    return copy.deepcopy([s for s in C.scripts if s["id"] == k][0])


def _get(res, n):
    return [r for r in res if r["name"] == n][0]


# I-1
def test_near_silent_voice_fails(tmp_path):
    from pipeline.audio import mix
    quiet = 1e-4 * np.sin(np.arange(SR) / SR * 2 * np.pi * 200)
    tl = Timeline([0.0], [[0.35]], 15.0)
    st = mix([[quiet]], tl, ["hook"], 1, str(tmp_path / "a.wav"))
    out = dict(OUT, voice_stats=st)
    assert not _get(run_checks(C, _s("A"), out), "voice_level")["ok"]


def test_clipping_is_counted():
    out = dict(OUT, voice_stats={"voice_rms_db": -20.0, "clipped": 0.01})
    assert not _get(run_checks(C, _s("A"), out), "voice_level")["ok"]


# I-2
def test_pill_typo_fails():
    s = _s("A")
    s["scenes"][3]["items"][0] = "Amry " + s["scenes"][3]["items"][0]
    r = _get(run_checks(C, s, OUT), "visible_claims")
    assert not r["ok"] and "Amry" in r["why"]


def test_image_tag_must_be_approved():
    s = _s("D")
    s["image"]["tag"] = "Taught by a world famous teacher"
    assert not _get(run_checks(C, s, OUT), "visible_claims")["ok"]


# I-3
def _write(tmp_path, mutate):
    dst = tmp_path / "clients" / "x"
    shutil.copytree(f"{ROOT}/clients/{CLIENT}", dst)
    d = json.loads((dst / "scripts.json").read_text(encoding="utf-8"))
    mutate(d)
    (dst / "scripts.json").write_text(json.dumps(d), encoding="utf-8")
    return str(tmp_path)


def test_voice_as_string_is_rejected(tmp_path):
    root = _write(tmp_path, lambda d: d["scripts"][0]["scenes"][0].__setitem__("voice", "Message us."))
    with pytest.raises(ClientError, match="voice"):
        load_client("x", root=root)


def test_duplicate_ids_rejected(tmp_path):
    root = _write(tmp_path, lambda d: d["scripts"][1].__setitem__("id", "A"))
    with pytest.raises(ClientError, match="duplicate"):
        load_client("x", root=root)


# I-4
def test_unknown_ad_id_errors(tmp_path):
    import run as runmod
    shutil.copytree(f"{ROOT}/clients/{CLIENT}", tmp_path / "clients" / CLIENT)
    with pytest.raises(ValueError, match="a"):
        runmod.run(CLIENT, ads=["a"], only="checks", root=str(tmp_path))


# I-5
def test_pipeline_does_not_import_old_scripts():
    code = ("import sys; sys.path.insert(0, r'%s');" % ROOT +
            "import run, pipeline.video as v, pipeline.audio as a;" +
            "a._helpers() if hasattr(a, '_helpers') else None; v._css(__import__('pipeline.client').client.load_client('" + CLIENT + "').brand);" +
            "bad=[m for m in sys.modules if m.startswith(('gen_ads','make_style_ads','make_vo','make_ad_images'))]; print(bad); sys.exit(1 if bad else 0)")
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=ROOT)
    assert r.returncode == 0, r.stdout + r.stderr


# I-6
def test_crash_in_checks_does_not_stop_run(tmp_path, monkeypatch):
    import run as runmod
    shutil.copytree(f"{ROOT}/clients/{CLIENT}", tmp_path / "clients" / CLIENT)
    real = runmod.checks.run_checks

    def boom(client, script, out):
        if script["id"] == "B":
            raise RuntimeError("bad mp4")
        return real(client, script, out)
    monkeypatch.setattr(runmod.checks, "run_checks", boom)
    d = runmod.run(CLIENT, only="checks", root=str(tmp_path))
    res = json.load(open(os.path.join(d, "checks.json"), encoding="utf-8"))
    assert set(res) == {"A", "B", "C", "CH", "D"}
    assert not _get(res["B"], "step_error")["ok"]
