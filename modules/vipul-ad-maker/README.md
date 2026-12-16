# Vipul's ad maker module

One command turns a client's approved ad scripts into draft ads for review: voiceover, a 9:16 video, feed and story images, and a check report.

```
python run.py example-studio
```

It stops at review. The team picks the best ads and the business owner approves them. **Nothing is posted, published or paid for.**

## Where it fits in the orchestration

| Step | This module |
|---|---|
| 1-2. Client info, research | Not here (input comes from the team or other modules) |
| 3. Strategy and scripts | `prompts/master_prompt.md` is the prompt used to write and score scripts. Its output is turned into `scripts.json` |
| 4. Voice, video, images | `run.py` (this module) |
| 5. Checks and team pick | `run.py` writes `checks.json` and `review.html` |
| 6. Owner approval | People, outside this module |

## The client folder (the shared format)

`clients/<client>/` holds three JSON files. Any other module can produce or read them.

- `brand.json`: name, phone, website, colours, logo files, photo folder, phone-screen page images. Paths may be relative to the client folder.
- `facts.json`
  - `claims`: the facts the owner approved, in exact words.
  - `approved_text`: other on-screen proof lines the owner approved.
  - `photos`: the photos the owner has cleared.
- `scripts.json`: the ads.
  - Each script has `id`, `status`, `voice`, `lang`, `scenes` and `claims`, plus an optional `image`.
  - Each scene has a `type` (`hook`, `circle`, `phone`, `chat`, `pills` or `end`), its on-screen text and its `voice` lines (a list).
  - Only scripts with `"status": "approved-script"` are made.

`clients/example-studio` is a **fictional** business with generated placeholder pictures, so the module can be tried without any real client data.

## Output

Each run makes a new folder, `clients/<client>/run/<date-time>/`. For each ad it holds:
- `video-9x16.mp4`, `feed-1080.png`, `story-1080x1920.png`
- `voice.wav` and `voice.json` (each line's start time and length)
- `audio-mix.wav`

The run folder also holds `checks.json`, `contact-sheet.png` and `review.html`.

**What the checks cover**
- Claims and on-screen proof lines match `facts.json` word for word.
- Only cleared photos are used.
- Text fits each scene.
- Blocked words (prices, "guarantee", "free", "cure" and so on, in English and Hindi) are caught.
- The video length matches the voice plan.
- The voice is not silent or clipped.
- Hindi ads get a note that a native speaker must check them.

## Options

```
python run.py example-studio --ad A,D          # only some ads
python run.py example-studio --only checks     # fast: text, claim and photo checks only
python run.py example-studio --only voice      # voice and audio mix only
```

## Setup (Windows)

- **Python 3** with `pip install numpy soundfile pillow imageio-ffmpeg kokoro-onnx pytest`.
- **Kokoro voice models** (open source, run offline): put `kokoro-v1.0.onnx` and `voices-v1.0.bin` in `tts/models/`. Get them from the kokoro-onnx releases page.
- **Node.js.** Videos are rendered with HyperFrames 0.9.38 through `npx` (`templates/hyperframes/package.json`).
- **Fonts.** Windows fonts are used by default: Segoe UI and Georgia. Set `font_black` or `image_fonts` in `brand.json` to use others.
- **Optional, for rendering without internet:** save GSAP 3.15.0 as `vendor/gsap.min.js` (`curl -L -o vendor/gsap.min.js https://cdn.jsdelivr.net/npm/gsap@3.15.0/dist/gsap.min.js`). Check its licence at https://gsap.com/standard-license first. Without the file, videos load GSAP from that CDN.

## Tests

```
python -m pytest tests -q            # fast tests
python -m pytest tests -q -m slow    # Kokoro voice and a real video render
```

Run them from this folder. Set `AD_TEST_CLIENT` to test another client folder.

## Rules this module keeps

- Only facts and photos the owner approved. No invented reviews, prices or results.
- Every video carries a `DRAFT | PENDING OWNER APPROVAL` label.
- Hindi voice and text need a native speaker's check before use.
