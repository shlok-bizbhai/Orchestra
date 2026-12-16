import json
import os
import subprocess

import imageio_ffmpeg
import numpy as np

from pipeline.client import ROOT
from pipeline.voice import SR

import run as runmod
from tests._client import CLIENT


class FakeVoice:
    def create(self, text, voice, speed, lang):
        return 0.3 * np.sin(np.arange(int(1.2 * SR)) / SR * 2 * np.pi * 200), SR


def fake_renderer(fail_on=None):
    def r(proj, wav, dst):
        if fail_on and f"{os.sep}{fail_on}{os.sep}" in proj + os.sep:
            raise RuntimeError("render failed on purpose")
        total = json.load(open(os.path.join(proj, "timeline.json")))["total"]
        subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-f", "lavfi", "-i", f"color=c=black:s=108x192:d={total}",
                        "-i", wav, "-shortest", dst], capture_output=True)
    return r


def _clone(tmp_path):
    import shutil
    shutil.copytree(os.path.join(ROOT, "clients", CLIENT), tmp_path / "clients" / CLIENT)
    return str(tmp_path)


def test_one_failure_does_not_stop_run(tmp_path):
    root = _clone(tmp_path)
    d = runmod.run(CLIENT, root=root, engine=FakeVoice(), renderer=fake_renderer("B"))
    assert sorted(x for x in os.listdir(d) if os.path.isdir(os.path.join(d, x))) == ["A", "B", "C", "CH", "D"]
    checks = json.load(open(os.path.join(d, "checks.json"), encoding="utf-8"))
    assert any(c["name"] == "step_error" and not c["ok"] for c in checks["B"])
    assert [c for c in checks["A"] if c["name"] == "video_length"][0]["ok"]
    assert os.path.exists(os.path.join(d, "review.html")) and os.path.exists(os.path.join(d, "contact-sheet.png"))


def test_new_folder_each_run(tmp_path):
    root = _clone(tmp_path)
    a = runmod.run(CLIENT, root=root, ads=["D"], only="checks")
    b = runmod.run(CLIENT, root=root, ads=["D"], only="checks")
    assert a != b and os.path.isdir(a) and os.path.isdir(b)


def test_only_checks_is_fast(tmp_path):
    root = _clone(tmp_path)
    d = runmod.run(CLIENT, root=root, only="checks")
    wavs = [f for _, _, fs in os.walk(d) for f in fs if f.endswith(".wav")]
    assert wavs == []
