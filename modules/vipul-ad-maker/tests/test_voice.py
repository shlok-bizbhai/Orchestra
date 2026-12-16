import numpy as np
import pytest

from pipeline.voice import SR, synth_lines


class Fake:
    def create(self, text, voice, speed, lang):
        return np.concatenate([np.zeros(2400), 0.5 * np.ones(4800), np.zeros(2400)]), SR


def test_trims_and_returns_one_array_per_line():
    out = synth_lines(["one", "two"], "af_heart", "en-us", engine=Fake())
    assert len(out) == 2
    for a in out:
        assert abs(len(a) - (4800 + 2 * 960)) <= 2


@pytest.mark.slow
def test_hindi_line_has_sound():
    a = synth_lines(["जानने के लिए हमें व्हाट्सऐप करें।"], "hf_alpha", "hi")[0]
    assert np.sqrt(np.mean(a ** 2)) > 0.01
