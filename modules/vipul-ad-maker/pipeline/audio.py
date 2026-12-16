"""Mix the music bed, whooshes and the voice into one 44.1 kHz stereo track."""
import numpy as np
import soundfile as sf

from pipeline.music import music_bed, whoosh
from pipeline.voice import SR as VSR

SR = 44100
MUSIC_GAIN = 0.45
VOICE_DB = -19.0
FADE_OUT = 1.1


def _resample(a):
    n = int(round(len(a) * SR / VSR))
    return np.interp(np.linspace(0, len(a) - 1, n), np.arange(len(a)), a)


def mix(lines, tl, scene_types, seed, out_wav):
    n = int(round(tl.total * SR))
    music = music_bed(tl.total, seed)[:n]
    bed = np.zeros((n, 2))
    bed[:len(music)] = music * MUSIC_GAIN
    for j, s in enumerate(tl.scene_starts[1:]):
        bed += whoosh(n, SR, max(0.0, s - 0.1), dur=0.6, gain=0.07, seed=j)
    voice = np.zeros(n)
    for scene_lines, starts in zip(lines, tl.line_starts):
        for a, st in zip(scene_lines, starts):
            r = _resample(a)
            i0 = int(st * SR)
            seg = r[: max(0, n - i0)]
            voice[i0:i0 + len(seg)] += seg
    nz = voice[np.abs(voice) > 1e-6]
    raw_rms = float(np.sqrt(np.mean(nz ** 2))) if len(nz) else 0.0   # level Kokoro gave, before we normalise
    if raw_rms > 0:
        voice *= 10 ** (VOICE_DB / 20) / raw_rms
    pre = bed + voice[:, None]
    clipped = float(np.mean(np.abs(pre) > 0.95))
    out = np.clip(pre, -0.95, 0.95)
    k = int(FADE_OUT * SR)
    out[-k:] *= np.linspace(1, 0, k)[:, None]
    sf.write(out_wav, out, SR, subtype="PCM_16")
    nz = voice[np.abs(voice) > 1e-6]
    rms = np.sqrt(np.mean(nz ** 2)) if len(nz) else 0.0
    return {"voice_rms_db": float(20 * np.log10(raw_rms + 1e-12)), "voice_out_db": float(20 * np.log10(rms + 1e-12)),
            "clipped": clipped, "peak": float(np.max(np.abs(out)))}
