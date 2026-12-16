"""Music bed and whoosh, copied from make_style_ads_v2.make_audio and make_style_ads_v3.whoosh
so the pipeline does not depend on the old scripts. Original sound, synthesised with numpy."""
import numpy as np


def music_bed(dur, seed):
    """Returns the stereo music bed (n, 2) at 44.1 kHz, as make_style_ads_v2.make_audio wrote it to a WAV."""
    sr = 44100
    n = int(sr * (dur + 1.0))
    t = np.arange(n) / sr
    rng = np.random.default_rng(seed)
    L = np.zeros(n)
    R = np.zeros(n)
    # drone: D2, A2, D3 with slight chorus and slow breathing
    for f, a in ((73.42, 0.22), (110.0, 0.15), (146.83, 0.10)):
        lfo = 0.75 + 0.25 * np.sin(2 * np.pi * 0.11 * t + rng.uniform(0, 6))
        L += a * lfo * np.sin(2 * np.pi * f * t)
        R += a * lfo * np.sin(2 * np.pi * (f + 0.35) * t)
    # soft pad: D major triad an octave up, slow swell
    for f, a in ((293.66, 0.045), (369.99, 0.035), (440.0, 0.04)):
        sw = 0.5 + 0.5 * np.sin(2 * np.pi * 0.07 * t + rng.uniform(0, 6))
        L += a * sw * np.sin(2 * np.pi * f * t)
        R += a * sw * np.sin(2 * np.pi * (f * 1.002) * t)
    # sparse bells (D major pentatonic) with a little echo
    notes = [587.33, 659.25, 739.99, 880.0, 987.77, 1174.66]
    tt = 0.6
    while tt < dur:
        f = float(rng.choice(notes))
        i0 = int(tt * sr)
        k = np.arange(min(int(3.2 * sr), n - i0)) / sr
        bell = (np.sin(2 * np.pi * f * k) + 0.4 * np.sin(2 * np.pi * 2 * f * k) + 0.18 * np.sin(2 * np.pi * 3.01 * f * k)) * np.exp(-k / 1.2)
        bell *= np.minimum(1, k / 0.01) * 0.075
        pan = rng.uniform(0.25, 0.75)
        for delay, gain in ((0.0, 1.0), (0.38, 0.38), (0.76, 0.18)):
            j = i0 + int(delay * sr)
            seg = bell[: max(0, n - j)]
            L[j:j + len(seg)] += seg * gain * (1 - pan)
            R[j:j + len(seg)] += seg * gain * pan
        tt += rng.uniform(1.5, 2.6)
    st = np.stack([L, R], axis=1)
    rms = np.sqrt(np.mean(st ** 2))
    st *= (10 ** (-19 / 20)) / rms          # about -19 dB RMS, close to the reference videos (about -17 dB)
    st = np.clip(st, -0.9, 0.9)
    return (st * 32767).astype("<i2").astype(np.float64) / 32768


def whoosh(n, sr, at, dur=0.55, gain=0.05, seed=0):
    rng = np.random.default_rng(seed)
    k = int(dur * sr)
    noise = rng.normal(size=k)
    sm = np.convolve(noise, np.ones(28) / 28, mode="same")
    x = np.arange(k) / k
    env = np.sin(np.pi * x) ** 2
    sig = sm * env
    sig = sig / (np.max(np.abs(sig)) + 1e-9) * gain
    pan = x                                                     # sweeps left to right
    i0 = int(at * sr)
    out = np.zeros((n, 2), dtype=np.float32)
    seg = min(k, n - i0)
    out[i0:i0 + seg, 0] = (sig * (1 - pan * 0.7))[:seg]
    out[i0:i0 + seg, 1] = (sig * (0.3 + pan * 0.7))[:seg]
    return out
