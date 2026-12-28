"""Generate a soft, original background track: a warm chord pad with gentle bell notes.

Made from scratch with sine waves, so there is no licensing to worry about.
Usage (standalone test): music.py out.wav [seconds] [seed]
"""
import sys
import wave
import zlib

import numpy as np

SR = 48000

# Calm four-chord progressions, as MIDI notes (low to high).
PROGRESSIONS = [
    [[50, 57, 61, 66], [47, 54, 57, 62], [43, 50, 54, 59], [45, 52, 57, 61]],  # Dmaj7  Bm7  Gmaj7  A
    [[48, 55, 59, 64], [45, 52, 55, 60], [41, 48, 52, 57], [43, 50, 55, 59]],  # Cmaj7  Am7  Fmaj7  G
    [[53, 60, 64, 69], [50, 57, 60, 65], [46, 53, 57, 62], [48, 55, 60, 64]],  # Fmaj7  Dm7  Bbmaj7 C
]


def hz(note):
    return 440.0 * 2 ** ((note - 69) / 12)


def smooth_env(n, attack, release):
    env = np.ones(n)
    a, r = int(attack * SR), int(release * SR)
    env[:a] = 0.5 - 0.5 * np.cos(np.linspace(0, np.pi, a))
    env[-r:] *= 0.5 + 0.5 * np.cos(np.linspace(0, np.pi, r))
    return env


def pad_voice(freq, t):
    """Two slightly detuned sines plus a quiet octave: a warm, chorus-like tone."""
    return (np.sin(2 * np.pi * freq * 0.9985 * t) + np.sin(2 * np.pi * freq * 1.0015 * t)
            + 0.18 * np.sin(2 * np.pi * freq * 2 * t)) / 2.2


def bell(freq, n):
    t = np.arange(n) / SR
    tone = np.sin(2 * np.pi * freq * t) + 0.12 * np.sin(2 * np.pi * freq * 2.76 * t) * np.exp(-t * 6)
    attack = np.minimum(1, t / 0.01)
    return tone * attack * np.exp(-t * 2.2)


def generate(seconds, seed=""):
    """Return a mono float32 track in -1..1 lasting `seconds`."""
    pick = zlib.crc32(seed.encode())
    chords = PROGRESSIONS[pick % len(PROGRESSIONS)]
    total = int(seconds * SR)
    out = np.zeros(total + SR * 2)
    span = seconds / len(chords)
    overlap = 1.0

    for i, chord in enumerate(chords):
        start = int(i * span * SR)
        n = int((span + overlap) * SR)
        t = np.arange(n) / SR + i * span
        env = smooth_env(n, overlap, overlap)
        pad = sum(pad_voice(hz(note), t) for note in chord) / len(chord)
        bass = 0.6 * np.sin(2 * np.pi * hz(chord[0] - 12) * t)
        out[start:start + n] += env * (0.55 * pad + 0.25 * bass)

        # Gentle bell arpeggio over the chord, an octave up.
        step = span / 4
        for k, note in enumerate([chord[1], chord[2], chord[3], chord[2]]):
            b_start = start + int(k * step * SR)
            b_len = int(2.5 * SR)
            out[b_start:b_start + b_len] += 0.11 * bell(hz(note + 12), b_len)

    # Slow "breathing" movement and a soft echo for space.
    t = np.arange(len(out)) / SR
    out *= 1 + 0.06 * np.sin(2 * np.pi * 0.15 * t)
    for delay, gain in ((0.33, 0.28), (0.66, 0.14), (0.99, 0.07)):
        d = int(delay * SR)
        out[d:] += gain * out[:-d].copy()

    # Round off any hard edges with a gentle low-pass.
    kernel = np.hanning(25)
    out = np.convolve(out, kernel / kernel.sum(), mode="same")[:total]

    fade_in, fade_out = int(1.2 * SR), int(2.0 * SR)
    out[:fade_in] *= np.linspace(0, 1, fade_in) ** 2
    out[-fade_out:] *= np.linspace(1, 0, fade_out) ** 2
    return (out / np.max(np.abs(out)) * 0.6).astype(np.float32)


def save(track, path):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((track * 32767).astype("<i2").tobytes())


if __name__ == "__main__":
    save(generate(float(sys.argv[2]) if len(sys.argv) > 2 else 15, sys.argv[3] if len(sys.argv) > 3 else ""), sys.argv[1])
