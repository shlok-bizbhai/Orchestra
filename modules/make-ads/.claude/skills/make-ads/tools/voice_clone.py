"""Give TTS lines the voice of a recorded sample (OpenVoice V2 tone colour conversion, MIT licence).

Runs in its own environment, d:/claude code/.venv-voice, which also holds the model, caches and temp
files (nothing goes to C:). render.py calls it once per ad with every voiced line:

    .venv-voice/Scripts/python.exe voice_clone.py SAMPLE LINE1.wav [LINE2.wav ...]

Each line is converted in place, keeping the TTS voice's words, pacing and pauses but taking the
timbre of SAMPLE. The sample's voice profile is cached in .venv-voice/models/se/, so it is worked
out only once per recording.
"""
import hashlib
import subprocess
import sys
import tempfile
from pathlib import Path

ENV = Path(__file__).resolve().parents[4] / ".venv-voice"
MODEL = ENV / "models" / "openvoice_v2" / "converter"
CACHE = ENV / "models" / "se"
TAU = 0.3   # lower keeps more of the sample's timbre; OpenVoice's default

import imageio_ffmpeg  # noqa: E402  (installed in .venv-voice too)
import torch  # noqa: E402
from openvoice.api import OpenVoiceBaseClass, ToneColorConverter  # noqa: E402


def converter():
    # OpenVoice's enable_watermark switch is broken (it is passed on to a base class that rejects
    # it), so the converter is built without the watermark model directly.
    conv = ToneColorConverter.__new__(ToneColorConverter)
    OpenVoiceBaseClass.__init__(conv, str(MODEL / "config.json"), device="cpu")
    conv.watermark_model = None
    conv.version = getattr(conv.hps, "_version_", "v1")
    conv.load_ckpt(str(MODEL / "checkpoint.pth"))
    return conv


def ffmpeg(*args):
    subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error", *map(str, args)], check=True)


def chunks(src, folder, sr, seconds=4.0):
    """The sample as clean mono pieces of about `seconds`, with silences taken out."""
    clean = folder / "sample.wav"
    ffmpeg("-i", src, "-ac", "1", "-ar", sr, "-af",
           "highpass=f=70,silenceremove=start_periods=1:stop_periods=-1:stop_duration=0.3:"
           "start_threshold=-42dB:stop_threshold=-42dB,loudnorm=I=-20", clean)
    ffmpeg("-i", clean, "-f", "segment", "-segment_time", seconds, folder / "part%03d.wav")
    parts = sorted(folder.glob("part*.wav"))
    return [p for p in parts if p.stat().st_size > sr * 2 * 1.2] or [clean]   # skip a tail under ~1.2 s


def main():
    sample, lines = Path(sys.argv[1]), [Path(p) for p in sys.argv[2:]]
    if not sample.exists():
        sys.exit(f"Voice sample not found: {sample}")
    conv = converter()
    sr = conv.hps.data.sampling_rate
    CACHE.mkdir(parents=True, exist_ok=True)
    key = CACHE / (hashlib.sha1(sample.read_bytes()).hexdigest()[:16] + ".pt")
    with tempfile.TemporaryDirectory(dir=ENV / "tmp") as tmp:
        tmp = Path(tmp)
        if key.exists():
            target = torch.load(key)
        else:
            target = conv.extract_se([str(p) for p in chunks(sample, tmp, sr)], se_save_path=str(key))
        # The source profile comes from these very lines, so whatever TTS voice made them works.
        src_files = []
        for i, line in enumerate(lines):
            f = tmp / f"src{i}.wav"
            ffmpeg("-i", line, "-ac", "1", "-ar", sr, f)
            src_files.append(f)
        source = conv.extract_se([str(f) for f in src_files])
        for f, line in zip(src_files, lines):
            out = tmp / (f.stem + "_vc.wav")
            conv.convert(str(f), source, target, output_path=str(out), tau=TAU)
            ffmpeg("-i", out, "-ac", "1", "-ar", 48000, line)   # back to render.py's format
    print(f"voice: {len(lines)} line(s) in the sample's voice")


if __name__ == "__main__":
    main()
