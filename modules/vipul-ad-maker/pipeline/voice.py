"""Speak each voice line with Kokoro (offline). Same trim rule as tts/make_vo.py."""
import os

import numpy as np

from pipeline.client import ROOT

SR = 24000
_engine = None


def trim(a, thr=0.012):
    idx = np.where(np.abs(a) > thr)[0]
    if not len(idx):
        return a
    pad = int(0.04 * SR)
    return a[max(0, idx[0] - pad): idx[-1] + pad]


def _kokoro():
    global _engine
    if _engine is None:
        from kokoro_onnx import Kokoro
        m = os.path.join(ROOT, "tts", "models")
        _engine = Kokoro(os.path.join(m, "kokoro-v1.0.onnx"), os.path.join(m, "voices-v1.0.bin"))
    return _engine


def synth_lines(lines, voice, lang, speed=1.0, engine=None):
    k = engine or _kokoro()
    out = []
    for line in lines:
        a, sr = k.create(line, voice=voice, speed=speed, lang=lang)
        assert sr == SR, f"expected {SR} Hz, got {sr}"
        out.append(trim(np.asarray(a, dtype=np.float64)))
    return out
