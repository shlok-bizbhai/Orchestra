import numpy as np
import soundfile as sf

from pipeline.audio import mix
from pipeline.timeline import Timeline
from pipeline.voice import SR


def test_length_and_voice_level(tmp_path):
    t = np.arange(int(1.5 * SR)) / SR
    line = 0.3 * np.sin(2 * np.pi * 220 * t)
    tl = Timeline(scene_starts=[0.0, 2.8], line_starts=[[0.35], [2.95]], total=15.0)
    out = tmp_path / "a.wav"
    stats = mix([[line], [line]], tl, ["hook", "end"], seed=3, out_wav=str(out))
    data, sr = sf.read(str(out))
    assert sr == 44100 and data.shape[1] == 2
    assert abs(len(data) / sr - 15.0) < 0.01
    assert -20 < stats["voice_out_db"] < -18 and stats["clipped"] == 0.0
    assert stats["peak"] <= 0.95
