"""Render a client's 4_creative.json into draft ad images and videos.

Usage: render.py ads/<client-slug> [--only AD_ID] [--images-only] [--audio-only] [--no-voice] [--no-music]

An ad with "look" (storyboard, noir, pop or chat) is drawn by tools/looks.py in that designed look, with each
product landing as the voice names it; every other ad uses the standard template (template/ad.html).
"""
import argparse
import asyncio
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
import wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import edge_tts
import imageio_ffmpeg
import numpy as np
from PIL import Image
from playwright.sync_api import sync_playwright

import looks
import music as music_lib

TEMPLATE = Path(__file__).resolve().parent.parent / "template" / "ad.html"
FPS = 60          # 60 fps keeps every move fluid on phones (Reels and Shorts accept it)
SIZES = {"1x1": (1080, 1080), "9x16": (1080, 1920)}
INTERNAL_KEYS = {"id", "type", "from", "photos", "photo_focus", "ai_visual_prompt", "dur", "layout", "theme", "themes",
                 "look", "kind", "cue", "icon", "photo", "thumb", "link_icon"}
ROOT = Path(__file__).resolve().parents[4]
VOICE_CACHE = ROOT / ".cache" / "voice"   # Edge voice lines with the time of every word, reused between runs
IMAGE_TYPES = {".jpg", ".jpeg", ".png", ".webp"}
MIN_PHOTO_SIDE = 1080
# Photos whose shorter side is below HD_SIDE are AI-upscaled (Real-ESRGAN) before rendering, so they stay
# sharp even full screen. The result is cached in ads/<slug>/_hd/ and reused until the photo changes.
HD_SIDE = 1600
HD_MAX = 2400      # the upscaled copy is scaled back down to this shorter side, to keep files light
UPSCALER = Path(__file__).resolve().parent.parent / "bin" / "realesrgan" / "realesrgan-ncnn-vulkan.exe"
NOTES = "notes.json"   # in clients/<slug>/images: what each photo is for
# Hinglish voiceover: Edge's Hindi "Swara" voice at its natural speed and pitch, reading each scene's
# Devanagari `voiceover_hi`, with no extra filter. Chosen by the user (Nov 2026) over Neerja, Emma,
# Ava, a softened Swara, ElevenLabs, Gemini and a cloned voice.
# 3_scripts.json may override with a top-level "voice" object.
VOICE = {"name": "hi-IN-SwaraNeural", "rate": "+0%", "pitch": "+0Hz"}
# A voice may carry "clone": a recording (path from the project root). Every line is then converted to
# that recording's voice by tools/voice_clone.py (OpenVoice V2), which runs in its own environment.
CLONE_PYTHON = ROOT / ".venv-voice" / "Scripts" / "python.exe"
SOFTEN = "anull"
# Gemini TTS ("engine": "gemini"): a voice directed by a plain-language description, which the Edge
# voices cannot follow. Needs GEMINI_API_KEY in .env (free key from aistudio.google.com/apikey).
GEMINI_MODEL = "gemini-3.8-flash-tts"
GEMINI_STYLE = ("A natural Indian female voice speaking fluent Hinglish. Medium pitch, warm and friendly "
                "tone, clear Indian pronunciation, smooth delivery, realistic conversational pauses and "
                "natural emotional expression, like a friend recommending jewellery she loves. Avoid robotic "
                "speech, exaggerated enthusiasm, or an artificial radio-announcer style.")
VOICE_LEAD = 0.15      # seconds of silence at the start of each scene before the line
VOICE_TAIL = 0.1       # seconds left free at the end of each scene
MAX_SPEEDUP = 1.10     # only a barely noticeable speed-up; longer lines must be shortened
VOICE_LOUDNESS = -17   # LUFS for the voice
MUSIC_LOUDNESS = -31   # LUFS for the music bed, which also dips further while the voice speaks
FINAL_LOUDNESS = -16   # LUFS for the finished mix (comfortable on phone speakers)
TRIM = "silenceremove=start_periods=1:start_threshold=-50dB"  # strip the TTS's leading silence


def load(folder, name):
    return json.loads((folder / name).read_text(encoding="utf-8"))


def customer_text(scripts, creative):
    """Yield (location, text) for every line a customer would see or hear."""
    for ad in scripts["ads"]:
        for key, value in ad["copy"].items():
            yield f"{ad['id']} copy.{key}", value
        for i, row in enumerate(ad["video"]):
            yield f"{ad['id']} video[{i}]", f"{row['on_screen']} {row['voiceover']} {row.get('voiceover_hi', '')}"
    for ad in creative["ads"]:
        yield from strings(ad, ad["id"])


def strings(value, where):
    """Every string a viewer could see in a creative ad (captions, hero cards, CTA), skipping internal keys."""
    if isinstance(value, str):
        yield where, value
    elif isinstance(value, list):
        for i, v in enumerate(value):
            yield from strings(v, f"{where}[{i}]")
    elif isinstance(value, dict):
        for k, v in value.items():
            if k not in INTERNAL_KEYS:
                yield from strings(v, f"{where}.{k}")


def preflight(folder, scripts, creative):
    """Stop the render if compliance failed or a banned term reached customer-facing text."""
    if load(folder, "5_compliance.json")["status"] != "pass":
        sys.exit("Stopped: 5_compliance.json is not 'pass'.")
    problems = []
    for term in load(folder, "1_brief.json")["banned_terms"]:
        pattern = re.compile(rf"\b{re.escape(term)}\b", re.IGNORECASE)
        problems += [f"'{term}' in {where}: {text}"
                     for where, text in customer_text(scripts, creative) if pattern.search(text)]
    if problems:
        sys.exit("Stopped: banned terms found.\n" + "\n".join(problems))


def find_images(slug):
    """Return (logo, photos) from clients/<slug>/images. Both are empty when no images were given."""
    folder = ROOT / "clients" / slug / "images"
    if not folder.is_dir():
        return None, {}
    logo, photos = None, {}
    for path in sorted(folder.iterdir()):
        if not path.is_file() or path.name == NOTES:
            continue
        if path.suffix.lower() not in IMAGE_TYPES:
            print(f"WARNING: skipped {path.name}: use JPG, PNG or WEBP")
        elif path.stem.lower() == "logo":
            logo = path
        else:
            photos[path.name] = path
    return logo, photos


def luminance(rgb):
    """Relative luminance (WCAG) of an (r, g, b) colour in 0-255."""
    def channel(c):
        c /= 255
        return c / 12.92 if c <= .03928 else ((c + .055) / 1.055) ** 2.4
    r, g, b = rgb[:3]
    return .2126 * channel(r) + .7152 * channel(g) + .0722 * channel(b)


def needs_plate(image, base):
    """True when any real part of a logo would vanish against the ad's base colour (such as dark
    lettering on a dark ad), so it is shown on a small light plate instead. Even a few percent can be
    a whole word, such as a black "JEWELLERS" under a coloured name, and a plate never hurts."""
    base = tuple(int(base.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
    lb = luminance(base)
    small = image.convert("RGBA").copy()
    small.thumbnail((240, 240))
    seen = faint = 0
    for r, g, b, a in np.asarray(small).reshape(-1, 4).tolist():
        if a < 128:
            continue
        seen += 1
        lo, hi = sorted((luminance((r, g, b)), lb))
        if (hi + .05) / (lo + .05) < 2.2:
            faint += 1
    return seen > 0 and faint / seen > .03


def prepare_logo(logo, folder, brand, palette):
    """Return (url, has_name, plate) for the logo, trimmed of empty transparent padding.

    Logo files often have wide transparent margins, which make the logo look tiny in its slot.
    `has_name` says the logo already spells out the store name, so the ads show it alone instead of
    repeating the name beside it. 4_creative.json `brand.logo_has_name` decides; without it, a wide
    logo (at least 1.25 times as wide as it is tall) is taken to include the name.
    """
    if not logo:
        return None, False, False
    image = Image.open(logo)
    image.load()
    if image.mode in ("RGBA", "LA", "PA") or (image.mode == "P" and "transparency" in image.info):
        image = image.convert("RGBA")
        box = image.getchannel("A").point(lambda a: 255 if a > 24 else 0).getbbox()
        if box:
            pad = round(max(box[2] - box[0], box[3] - box[1]) * .02)
            box = (max(0, box[0] - pad), max(0, box[1] - pad),
                   min(image.width, box[2] + pad), min(image.height, box[3] + pad))
            image = image.crop(box)
    else:
        print(f"WARNING: {logo.name} has no transparent background, so it shows as a box on the dark ads. "
              "Ask the owner for a PNG with a transparent background.")
    out = folder / "logo.png"
    image.save(out)
    has_name = brand.get("logo_has_name")
    if has_name is None:
        has_name = image.width >= 1.25 * image.height
    plate = image.mode == "RGBA" and needs_plate(image, palette.get("base", "#0a0f1e"))
    return out.as_uri(), bool(has_name), plate


def upscale(path, target):
    """AI-upscale one photo 4x with Real-ESRGAN and save it as a high-quality JPG. True on success."""
    if not UPSCALER.exists():
        return False
    # Full paths: the upscaler runs from its own folder, so a relative path would land in there.
    path, target = Path(path).resolve(), Path(target).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    raw = target.with_suffix(".x4.png")
    run = subprocess.run([str(UPSCALER), "-i", str(path), "-o", str(raw), "-n", "realesrgan-x4plus", "-s", "4"],
                         cwd=UPSCALER.parent, capture_output=True, text=True)
    if run.returncode != 0 or not raw.exists():
        return False
    with Image.open(raw) as image:
        image = image.convert("RGB")
        short = min(image.size)
        if short > HD_MAX:
            scale = HD_MAX / short
            image = image.resize((round(image.width * scale), round(image.height * scale)), Image.LANCZOS)
        image.save(target, quality=94, subsampling=0)
    raw.unlink()
    return True


def hd_photos(folder, photos, used):
    """Return the photos with every small one that an ad uses swapped for an AI-upscaled copy."""
    out, made, missing = dict(photos), [], False
    for name in sorted(used & photos.keys()):
        path = photos[name]
        with Image.open(path) as image:
            w, h = image.size
        if min(w, h) >= HD_SIDE:
            continue
        target = (folder / "_hd" / f"{path.stem}-{w}x{h}-{int(path.stat().st_mtime)}.jpg").resolve()
        if target.exists() or upscale(path, target):
            out[name] = target
            made.append(f"{name} ({w}x{h})")
        else:
            missing = True
    if made:
        print(f"Sharpened {len(made)} small photo(s) with AI upscaling: " + ", ".join(made))
    if missing:
        print("WARNING: AI upscaling is not available (bin/realesrgan missing, or no graphics card with Vulkan), "
              "so small photos may look soft. See SKILL.md, Setup.")
    return out


def load_notes(slug, photos):
    """Read clients/<slug>/images/notes.json, which says what each photo is for.

    Stops if a photo has no note, so a photo is never used without knowing its purpose.
    """
    path = ROOT / "clients" / slug / "images" / NOTES
    notes = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    missing = [name for name in photos if name not in notes]
    if missing:
        sys.exit(f"Stopped: no note for {', '.join(missing)} in clients/{slug}/images/{NOTES}. "
                 "Ask the user what each photo is for, then add it (see SKILL.md).")
    return notes


def check_photo_use(creative, notes):
    """A photo marked own_ad must appear in exactly one ad, and in no other."""
    users = {}
    for ad in creative["ads"]:
        for name in ad.get("photos", []):
            users.setdefault(name, []).append(ad["id"])
    for name, note in notes.items():
        if note.get("own_ad") and len(users.get(name, [])) != 1:
            sys.exit(f"Stopped: {name} is marked own_ad ({note.get('purpose', '')}), so exactly one ad "
                     f"must use it; it is used by: {', '.join(users.get(name, [])) or 'none'}.")


def photos_for_ad(ad, photos):
    """Use only the photos step 4 chose. An ad that chose none uses the no-photo design."""
    chosen = ad.get("photos", [])
    missing = [name for name in chosen if name not in photos]
    if missing:
        sys.exit(f"Stopped: {ad['id']} uses photos not in the images folder: {', '.join(missing)}")
    return [photos[name] for name in chosen]


def glint_spots(path, n=3):
    """Up to `n` small, bright highlights in a photo (glints on metal or stones), as [x, y] fractions,
    for the sparkle effect. Uses local contrast, so a plain bright background does not count."""
    from PIL import ImageFilter
    with Image.open(path) as image:
        grey = image.convert("L")
        grey.thumbnail((240, 240))
    fine = np.asarray(grey.filter(ImageFilter.GaussianBlur(1)), float)
    wide = np.asarray(grey.filter(ImageFilter.GaussianBlur(9)), float)
    score = fine - wide + .15 * fine
    h, w = score.shape
    keep = np.full_like(score, -1e9)
    keep[int(h * .14):int(h * .86), int(w * .12):int(w * .88)] = 0
    score = score + keep
    spots = []
    for _ in range(n):
        y, x = np.unravel_index(np.argmax(score), score.shape)
        if score[y, x] < 0:
            break
        spots.append([round(x / w, 3), round(y / h, 3)])
        score[max(0, y - h // 5):y + h // 5, max(0, x - w // 5):x + w // 5] = -1e9   # keep them apart
    return spots


def check_approved(folder):
    """Final ads have no draft banner, so only an owner-approved, real client may have them."""
    if load(folder, "1_brief.json").get("fictional"):
        sys.exit("Stopped: fictional demo clients never get final ads.")
    approval_path = folder / "approval.json"
    approval = json.loads(approval_path.read_text(encoding="utf-8")) if approval_path.exists() else {}
    if approval.get("approved") is not True or not approval.get("approved_by"):
        sys.exit("Stopped: approval.json is not filled in. Final ads need the owner's approval.")


def open_ad(browser, spec, size, mode):
    width, height = size
    page = browser.new_page(viewport={"width": width, "height": height})
    page.goto(TEMPLATE.as_uri())
    sizes = page.evaluate("([s, o]) => setup(s, o)", [spec, {"width": width, "height": height, "mode": mode}])
    for image in sizes:
        if max(image["width"], image["height"]) < MIN_PHOTO_SIDE:
            print(f"WARNING: {image['name']} is only {image['width']}x{image['height']} and may look blurry")
    return page


def overflow_check(page, label):
    """Report any text that runs outside the frame, which a screenshot might hide."""
    clipped = page.evaluate("""() => [...document.querySelectorAll('.fitbox')].filter(
        n => n.scrollHeight > n.clientHeight + 1 || n.scrollWidth > n.clientWidth + 1).length""")
    if clipped:
        print(f"WARNING: {label}: {clipped} scene(s) overflow")


def render_image(browser, spec, size, out):
    page = open_ad(browser, spec, size, "static")
    page.evaluate("seek(0)")
    overflow_check(page, out.name)
    page.screenshot(path=str(out))
    page.close()


def render_video(browser, spec, size, out):
    page = open_ad(browser, spec, size, "video")
    overflow_check(page, out.name)
    duration = sum(s["dur"] for s in spec["scenes"])
    ffmpeg = subprocess.Popen(
        [imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error",
         "-f", "image2pipe", "-c:v", "mjpeg", "-r", str(FPS), "-i", "-",
         "-vf", "scale=in_range=full:out_range=tv,format=yuv420p", "-color_range", "tv",
         "-c:v", "libx264", "-crf", "19",
         "-movflags", "+faststart", str(out)],
        stdin=subprocess.PIPE)
    for frame in range(int(duration * FPS)):
        page.evaluate("t => seek(t)", frame / FPS)
        ffmpeg.stdin.write(page.screenshot(type="jpeg", quality=95))
    ffmpeg.stdin.close()
    if ffmpeg.wait() != 0:
        sys.exit(f"ffmpeg failed on {out}")
    page.close()


def env_value(name):
    path = ROOT / ".env"
    found = re.search(rf"^{name}=(.*)$", path.read_text(encoding="utf-8"), re.M) if path.exists() else None
    return found.group(1).strip().strip("\"'") if found else ""


def gemini_speak(text, voice, mp3):
    """One line from Gemini TTS, saved as a WAV file at `mp3` (ffmpeg reads it by content)."""
    import base64
    import urllib.error
    import urllib.request
    key = env_value("GEMINI_API_KEY")
    if not key:
        sys.exit("GEMINI_API_KEY is empty in .env (free key: aistudio.google.com/apikey).")
    prompt = f"{voice.get('style', GEMINI_STYLE)}\n\nSay this line, and nothing else:\n{text}"
    body = json.dumps({"contents": [{"parts": [{"text": prompt}]}],
                       "generationConfig": {"responseModalities": ["AUDIO"], "speechConfig": {
                           "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice["name"]}}}}}).encode()
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{voice.get('model', GEMINI_MODEL)}:generateContent"
    for attempt in range(1, 7):
        try:
            req = urllib.request.Request(url, data=body, headers={"x-goog-api-key": key, "Content-Type": "application/json"})
            reply = json.load(urllib.request.urlopen(req, timeout=120))
            part = reply["candidates"][0]["content"]["parts"][0]["inlineData"]
            break
        except urllib.error.HTTPError as error:
            detail = error.read().decode("utf-8", "replace")[:300]
            if error.code not in (429, 500, 503) or attempt == 6:
                sys.exit(f"Gemini TTS failed ({error.code}): {detail}")
            wait = 20 * attempt
            print(f"Gemini TTS busy or rate-limited ({error.code}); retrying in {wait} s")
            time.sleep(wait)
        except (KeyError, IndexError):
            if attempt == 6:
                sys.exit(f"Gemini TTS returned no audio for: {text}")
            time.sleep(5)
    rate = int(re.search(r"rate=(\d+)", part.get("mimeType", "")).group(1)) if "rate=" in part.get("mimeType", "") else 24000
    with wave.open(str(mp3), "wb") as w:   # raw 16-bit mono PCM -> WAV
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes(base64.b64decode(part["data"]))


# ElevenLabs ("engine": "eleven"): the free plan may use the built-in (premade) voices only.
ELEVEN_VOICES = {"sarah": "EXAVITQu4vr4xnSDxMaL", "matilda": "XrExE9yKIg1WjnnlVkGX",
                 "lily": "pFZP5JQG7iQjIQuC4Bku", "alice": "Xb7hH8MSUJpSbSDYk0k2"}


def eleven_speak(text, voice, mp3):
    import urllib.error
    import urllib.request
    key = env_value("ELEVEN_LABS_API")
    if not key:
        sys.exit("ELEVEN_LABS_API is empty in .env.")
    vid = ELEVEN_VOICES.get(voice["name"].lower(), voice["name"])
    body = json.dumps({"text": text, "model_id": voice.get("model", "eleven_multilingual_v2"),
                       "voice_settings": {"stability": 0.5, "similarity_boost": 0.75, "style": 0.2,
                                          "use_speaker_boost": True, "speed": voice.get("speed", 1.0)}}).encode()
    req = urllib.request.Request(f"https://api.elevenlabs.io/v1/text-to-speech/{vid}?output_format=mp3_44100_128",
                                 data=body, headers={"xi-api-key": key, "Content-Type": "application/json"})
    try:
        Path(mp3).write_bytes(urllib.request.urlopen(req, timeout=90).read())
    except urllib.error.HTTPError as error:
        sys.exit(f"ElevenLabs failed ({error.code}): {error.read().decode('utf-8', 'replace')[:300]}")


def speak(text, voice, mp3, wav):
    """Synthesise one line, decode it to WAV and return its length in seconds."""
    if voice.get("engine") in ("gemini", "eleven"):
        (gemini_speak if voice["engine"] == "gemini" else eleven_speak)(text, voice, mp3)
        subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error", "-i", str(mp3),
                        "-af", f"{TRIM},areverse,{TRIM},areverse", "-ar", "48000", "-ac", "1", str(wav)], check=True)
        with wave.open(str(wav)) as w:
            return w.getnframes() / w.getframerate()
    shutil.copy(edge_line(text, voice)[0], mp3)
    subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error", "-i", str(mp3),
                    "-af", f"{TRIM},areverse,{TRIM},areverse,{SOFTEN}",
                    "-ar", "48000", "-ac", "1", str(wav)], check=True)
    with wave.open(str(wav)) as w:
        return w.getnframes() / w.getframerate()


def wav_length(path):
    with wave.open(str(path)) as w:
        return w.getnframes() / w.getframerate()


def edge_line(text, voice):
    """(mp3, info) for one line in an Edge voice, cached in .cache/voice. info has the time of every word
    ("words": [{"t", "text"}]), the leading silence the mix trims off ("lead") and the trimmed length."""
    key = hashlib.sha1(f"{voice['name']}|{voice['rate']}|{voice['pitch']}|{text}".encode()).hexdigest()[:16]
    mp3, meta = VOICE_CACHE / f"{key}.mp3", VOICE_CACHE / f"{key}.json"
    if not meta.exists():
        VOICE_CACHE.mkdir(parents=True, exist_ok=True)

        async def run():
            tts = edge_tts.Communicate(text, voice["name"], rate=voice["rate"], pitch=voice["pitch"], boundary="WordBoundary")
            audio, words = bytearray(), []
            async for chunk in tts.stream():
                if chunk["type"] == "audio":
                    audio += chunk["data"]
                elif chunk["type"] == "WordBoundary":
                    words.append({"t": chunk["offset"] / 1e7, "text": chunk["text"]})
            return bytes(audio), words
        # Playwright's sync API owns this thread's event loop, so run the TTS in its own thread.
        # The voice service is online, so retry a few times if the connection drops.
        for attempt in range(1, 5):
            try:
                with ThreadPoolExecutor(1) as pool:
                    audio, words = pool.submit(asyncio.run, run()).result()
                if audio:
                    break
                raise RuntimeError("no audio")
            except Exception as error:
                if attempt == 4:
                    sys.exit(f"The voice service failed 4 times ({type(error).__name__}). Check the internet connection and rerun.")
                print(f"Voice service did not answer ({type(error).__name__}); retrying in {attempt * 5} s")
                time.sleep(attempt * 5)
        mp3.write_bytes(audio)
        ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
        with tempfile.TemporaryDirectory() as tmp:
            raw, head, full = (Path(tmp) / f"{k}.wav" for k in "rhf")
            for target, af in ((raw, "anull"), (head, TRIM), (full, f"{TRIM},areverse,{TRIM},areverse")):
                subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-i", str(mp3), "-af", af, "-ar", "48000", "-ac", "1",
                                str(target)], check=True)
            info = {"text": text, "words": words, "lead": wav_length(raw) - wav_length(head), "length": wav_length(full)}
        meta.write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
    return mp3, json.loads(meta.read_text(encoding="utf-8"))


def voice_timings(script_ad, voice, n):
    """Per scene, the voice line's word timings (None for a scene with no line, or a voice without timings)."""
    if voice.get("engine") in ("gemini", "eleven"):
        return [None] * n
    out = []
    for row in script_ad["video"][:n]:
        text = line_text(row, voice)
        out.append(edge_line(text, voice)[1] if text else None)
    return out + [None] * (n - len(out))


LOOK_TIMING = {"lead": VOICE_LEAD, "tail": VOICE_TAIL, "speedup": MAX_SPEEDUP}


def fitted_look(ad, script_ad, voice):
    """(ad with scene durations that fit its voice lines, timings) for a look ad. The same with or without
    --no-voice, so the video's length never depends on whether the voice is mixed in."""
    timings = voice_timings(script_ad, voice, len(ad["scenes"]))
    return looks.fit_durations(ad, timings, LOOK_TIMING), timings


LOOK_STILL_THEME = {"pop": "pop"}   # the 1x1 still: the bold pop theme, else the standard look (its other themes use thin italics)


def render_look(browser, ad, script_ad, voice, spec, logo_file, out_root, images_only, audio):
    """One look ad: the video and its 9x16 still from tools/looks.py, the 1x1 still from the standard template."""
    fitted, timings = fitted_look(ad, script_ad, voice)
    board, html, poster = looks.build(fitted, spec["brand"], spec["photoPaths"], logo_file, timings, LOOK_TIMING, spec["banner"])
    still = {**spec, "theme": ad.get("theme", LOOK_STILL_THEME.get(ad["look"], ""))}
    out = out_root / "images" / f"{ad['id']}_1x1.png"
    render_image(browser, still, SIZES["1x1"], out)
    print("image", out)
    video, frame = out_root / "videos" / f"{ad['id']}_9x16.mp4", out_root / "images" / f"{ad['id']}_9x16.png"
    warnings = looks.render(browser, html, board.total, poster, video, frame, FPS, imageio_ffmpeg.get_ffmpeg_exe(),
                            video=not images_only, label=ad["id"])
    print("image", frame)
    for line in warnings:
        print("WARNING:", line)
    if not images_only:
        add_audio(script_ad, fitted, video, voice, **audio)
        print(f"video {video} ({ad['look']} look, {board.total:.1f} s)")


def check_looks(creative, scripts, photos):
    """Stop before rendering if a look ad's data is incomplete."""
    rows = {ad["id"]: len(ad["video"]) for ad in scripts["ads"]}
    problems = []
    for ad in creative["ads"]:
        if not ad.get("look"):
            continue
        problems += looks.validate(ad)
        if rows.get(ad["id"]) != len(ad.get("scenes", [])):
            problems.append(f"{ad['id']}: {rows.get(ad['id'], 0)} script rows but {len(ad.get('scenes', []))} scenes; "
                            "a look ad needs exactly one voice line per scene")
        if not ad.get("static", {}).get("headline"):
            problems.append(f"{ad['id']}: needs a static (headline, cta) for its 1x1 image")
        problems += [f"{ad['id']}: photo {name} is not in the images folder" for name in ad.get("photos", []) if name not in photos]
    if problems:
        sys.exit("Stopped: fix these look ads in 4_creative.json / 3_scripts.json first.\n" + "\n".join(problems))


def clone_voice(sample, wavs):
    """Turn every line into the voice of a recorded sample (tools/voice_clone.py, run in .venv-voice)."""
    sample = Path(sample) if Path(sample).is_absolute() else ROOT / sample
    if not CLONE_PYTHON.exists():
        sys.exit(f"Voice cloning is not installed ({CLONE_PYTHON} missing). See SKILL.md, Voice.")
    run = subprocess.run([str(CLONE_PYTHON), str(Path(__file__).with_name("voice_clone.py")), str(sample),
                          *map(str, wavs)], capture_output=True, text=True)
    if run.returncode != 0:
        sys.exit("Voice cloning failed:\n" + run.stderr[-1500:])


def line_text(row, voice):
    """The line the voice reads: Devanagari `voiceover_hi` for a Hindi voice, or the Roman Hinglish
    `voiceover` when the voice has "script": "roman" (an Indian-English voice reads Roman best)."""
    keys = ("voiceover", "voiceover_hi") if voice.get("script") == "roman" else ("voiceover_hi", "voiceover")
    return (row.get(keys[0]) or row.get(keys[1]) or "").strip()


def add_audio(script_ad, creative_ad, video, voice, speech=True, music=True):
    """Add the voiceover and/or a soft background track to a rendered video.

    The voice speaks each scene's `voiceover_hi` (Devanagari, read naturally by the Hindi voice,
    falling back to `voiceover`) at the start of that scene. The music sits quietly underneath and
    dips further while the voice speaks. Any audio already in the video is replaced, so this can be
    rerun safely.
    """
    if not (speech or music):
        return
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    durations = [s["dur"] for s in creative_ad["scenes"]]
    rows = script_ad["video"] if speech else []
    if speech and len(rows) != len(durations):
        print(f"WARNING: {creative_ad['id']}: {len(rows)} script rows but {len(durations)} scenes; voicing the first {min(len(rows), len(durations))}")
    total = sum(durations)
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        inputs, filters, start = [], [], 0.0
        lines = {}
        for i, row in enumerate(rows[:len(durations)]):
            text = line_text(row, voice)
            if text:
                speak(text, voice, tmp / f"{i}.mp3", tmp / f"{i}.wav")
                lines[i] = tmp / f"{i}.wav"
        if lines and voice.get("clone"):
            clone_voice(voice["clone"], list(lines.values()))
        for i, (row, dur) in enumerate(zip(rows, durations)):
            if i in lines:
                with wave.open(str(lines[i])) as w:
                    length = w.getnframes() / w.getframerate()
                # A line may run on into following beats that have no voiceover of their own.
                spare = 0.0
                for later_row, later_dur in zip(rows[i + 1:], durations[i + 1:]):
                    if line_text(later_row, voice):
                        break
                    spare += later_dur
                room = dur + spare - VOICE_LEAD - VOICE_TAIL
                tempo = max(1.0, length / room)
                if tempo > MAX_SPEEDUP:
                    print(f"WARNING: {creative_ad['id']} scene {i + 1}: line is {length:.1f}s but only {room:.1f}s is free; shorten it")
                    tempo = MAX_SPEEDUP
                delay = int((start + VOICE_LEAD) * 1000)
                filters.append(f"[{len(inputs) + 1}:a]atempo={tempo:.3f},adelay={delay}|{delay}[v{len(inputs)}]")
                inputs.append(tmp / f"{i}.wav")
            start += dur
        n_voice = len(inputs)
        if n_voice:
            labels = "".join(f"[v{i}]" for i in range(n_voice))
            # Soften the harsh upper range and add a little warmth before levelling the voice.
            filters.append(f"{labels}amix=inputs={n_voice}:normalize=0,"
                           "equalizer=f=6500:t=q:w=1.5:g=-4,highshelf=f=9000:g=-3,bass=f=180:g=2,"
                           f"loudnorm=I={VOICE_LOUDNESS}:TP=-3,aresample=48000,apad[voice]")
        if music:
            music_wav = tmp / "music.wav"
            music_lib.save(music_lib.generate(total, creative_ad["id"]), music_wav)
            filters.append(f"[{n_voice + 1}:a]loudnorm=I={MUSIC_LOUDNESS}:TP=-6,aresample=48000[music]")
            inputs.append(music_wav)
        if n_voice and music:
            filters += [
                "[voice]asplit=2[vmain][vkey]",
                "[music][vkey]sidechaincompress=threshold=0.03:ratio=3:attack=120:release=900[bed]",
                f"[bed][vmain]amix=inputs=2:duration=first:normalize=0,"
                f"loudnorm=I={FINAL_LOUDNESS}:TP=-2,aresample=48000[out]",
            ]
        else:
            only = "voice" if n_voice else "music"
            filters.append(f"[{only}]loudnorm=I={FINAL_LOUDNESS}:TP=-2,aresample=48000[out]")
        voiced = tmp / "voiced.mp4"
        cmd = [ffmpeg, "-y", "-loglevel", "error", "-i", str(video)]
        for path in inputs:
            cmd += ["-i", str(path)]
        cmd += ["-filter_complex", ";".join(filters), "-map", "0:v", "-map", "[out]",
                "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-t", str(total),
                "-movflags", "+faststart", str(voiced)]
        if subprocess.run(cmd).returncode != 0:
            sys.exit(f"ffmpeg failed adding voice to {video}")
        shutil.move(str(voiced), str(video))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("--only")
    parser.add_argument("--images-only", action="store_true")
    parser.add_argument("--audio-only", "--voice-only", dest="audio_only", action="store_true",
                        help="only (re)add voiceover and music to videos already rendered")
    parser.add_argument("--no-voice", action="store_true", help="leave out the voiceover")
    parser.add_argument("--no-music", action="store_true", help="leave out the background music")
    parser.add_argument("--final", action="store_true",
                        help="render approved ads without the draft banner, into final/")
    parser.add_argument("--theme", help="only this theme (editorial, cinematic or pop), when 4_creative.json lists themes")
    args = parser.parse_args()

    scripts = load(args.folder, "3_scripts.json")
    creative = load(args.folder, "4_creative.json")
    preflight(args.folder, scripts, creative)
    banner = creative["banner"]
    out_root = args.folder
    if args.final:
        check_approved(args.folder)
        banner, out_root = "", args.folder / "final"

    (out_root / "images").mkdir(parents=True, exist_ok=True)
    (out_root / "videos").mkdir(parents=True, exist_ok=True)

    voice = {**VOICE, **scripts.get("voice", {})}
    script_ads = {ad["id"]: ad for ad in scripts["ads"]}

    audio = {"speech": not args.no_voice, "music": not args.no_music}
    # 4_creative.json "themes" renders every ad once per theme (an A/B test of looks), as <ad>_<theme>_...;
    # without it, each ad is rendered once in the standard look.
    themes = [t for t in creative.get("themes", [""]) if not args.theme or t == args.theme] or [""]
    stem = lambda ad_id, theme: f"{ad_id}_{theme}" if theme else ad_id

    if args.audio_only:
        for ad in creative["ads"]:
            if args.only and ad["id"] != args.only:
                continue
            if ad.get("look"):
                out = out_root / "videos" / f"{ad['id']}_9x16.mp4"
                if out.exists():
                    add_audio(script_ads[ad["id"]], fitted_look(ad, script_ads[ad["id"]], voice)[0], out, voice, **audio)
                    print("audio", out)
                else:
                    print(f"WARNING: {out} not rendered yet; skipped")
                continue
            for theme in themes:
                out = out_root / "videos" / f"{stem(ad['id'], theme)}_9x16.mp4"
                if not out.exists():
                    print(f"WARNING: {out} not rendered yet; skipped")
                    continue
                add_audio(script_ads[ad["id"]], ad, out, voice, **audio)
                print("audio", out)
        return

    slug = args.folder.resolve().name
    logo, photos = find_images(slug)
    check_photo_use(creative, load_notes(slug, photos))
    used = {name for ad in creative["ads"] if not args.only or ad["id"] == args.only for name in ad.get("photos", [])}
    photos = hd_photos(args.folder, photos, used)
    check_looks(creative, scripts, photos)
    print(f"Images: {len(photos)} photo(s), {'a logo' if logo else 'no logo'}."
          + ("" if photos else " Using the no-photo design."))
    if not logo:
        print(f"No logo in clients/{slug}/images. If the intake PDF has one, run tools/intake_logo.py {slug} (see SKILL.md).")

    with sync_playwright() as p, tempfile.TemporaryDirectory() as tmp:
        logo_url, logo_has_name, logo_plate = prepare_logo(logo, Path(tmp), creative.get("brand", {}), creative["palette"])
        if logo:
            print(("Logo: shown on its own (it includes the name)" if logo_has_name else "Logo: shown beside the store name")
                  + (", on a light plate because it is too dark for the ad background." if logo_plate else "."))
        browser = p.chromium.launch(channel="chrome", headless=True)
        for ad in creative["ads"]:
            if args.only and ad["id"] != args.only:
                continue
            glints = [glint_spots(path) for path in photos_for_ad(ad, photos)]
            if ad.get("look"):
                spec = {"banner": banner, "palette": creative["palette"], "brand": creative.get("brand", {}),
                        "layout": "standard", **ad, "photoUrls": [path.as_uri() for path in photos_for_ad(ad, photos)],
                        "photoGlints": glints, "logoUrl": logo_url, "logoHasName": logo_has_name, "logoPlate": logo_plate}
                render_look(browser, ad, script_ads[ad["id"]], voice, {**spec, "photoPaths": photos},
                            Path(tmp) / "logo.png" if logo else None, out_root, args.images_only, audio)
                continue
            for theme in themes:
                spec = {"banner": banner, "palette": creative["palette"], "brand": creative.get("brand", {}),
                        "layout": creative.get("layout", "standard"), **ad, "theme": theme,
                        "photoUrls": [path.as_uri() for path in photos_for_ad(ad, photos)], "photoGlints": glints,
                        "logoUrl": logo_url, "logoHasName": logo_has_name, "logoPlate": logo_plate}
                for name, size in SIZES.items():
                    out = out_root / "images" / f"{stem(ad['id'], theme)}_{name}.png"
                    render_image(browser, spec, size, out)
                    print("image", out)
                if not args.images_only:
                    out = out_root / "videos" / f"{stem(ad['id'], theme)}_9x16.mp4"
                    render_video(browser, spec, SIZES["9x16"], out)
                    add_audio(script_ads[ad["id"]], ad, out, voice, **audio)
                    print("video", out)
        browser.close()


if __name__ == "__main__":
    main()
