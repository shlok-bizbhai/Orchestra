import os

import imageio_ffmpeg
import numpy as np
import pytest
import soundfile as sf

from pipeline.client import load_client
from pipeline.timeline import Timeline
from pipeline.video import build_project, render
from tests._client import CLIENT

TL = Timeline(scene_starts=[0, 3.1, 6.4, 10.0, 13.2], line_starts=[[0.35], [3.25], [6.55], [10.15], [13.35]], total=17.6)


def _a():
    c = load_client(CLIENT)
    return c, [s for s in c.scripts if s["id"] == "A"][0]


def test_html_uses_timeline(tmp_path):
    c, s = _a()
    proj = build_project(c, s, TL, str(tmp_path / "p"))
    h = open(os.path.join(proj, "index.html"), encoding="utf-8").read()
    assert 'data-duration="17.6"' in h and 'data-start="3.1"' in h
    assert "DRAFT  |  PENDING OWNER APPROVAL" in h and c.brand["phone"] in h


def test_no_assistant_files(tmp_path):
    c, s = _a()
    proj = build_project(c, s, TL, str(tmp_path / "p"))
    assert not [f for f in os.listdir(proj) if f.endswith(".md")]  # no instruction files copied into the project


@pytest.mark.slow
def test_render_A(tmp_path):
    c, s = _a()
    proj = build_project(c, s, TL, str(tmp_path / "p"))
    wav = str(tmp_path / "s.wav")
    sf.write(wav, np.zeros((int(17.6 * 44100), 2)), 44100)
    dst = str(tmp_path / "a.mp4")
    render(proj, wav, dst)
    _, secs = imageio_ffmpeg.count_frames_and_secs(dst)
    assert abs(secs - 17.6) < 0.5
