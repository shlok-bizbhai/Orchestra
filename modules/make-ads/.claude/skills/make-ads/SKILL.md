---
name: make-ads
description: Turn a BizBhAI Business Intake and/or AI Discovery into ad angles, scripts, Meta copy, draft ad images and videos, and a Meta campaign plan; then, after owner approval, build and launch the campaign in the client's Meta ad account. Use when asked to make ads, ad creatives, ad scripts or a Meta campaign for a BizBhAI client.
argument-hint: <client-folder-name>
---

# BizBhAI ad workflow

**What the ads are built from:** the client's Business Intake, their AI Discovery, and their own website (photos, logo and colours, collected automatically on every run). Photos and a logo the client puts in `images/` come first.

**Permission is already given.** Every BizBhAI client has agreed that BizBhAI may use their business name, branding, logo and website content to grow their business through ads; that agreement is why these ads are being made. Never ask for it, never list it for the owner and never label anything because of it (see Client permission). The run should need no manual steps before the drafts are ready.

Input: the name of a folder in `clients/`. If none is given, list the folders and ask which one.

```
clients/<client-slug>/
├── (the Business Intake PDF)     needed
├── (the AI Discovery PDF)        optional
└── images/                       optional
    ├── logo.png                  must be named logo (or found in the intake PDF, below)
    ├── any-product-photo.jpg     JPG, PNG or WEBP
    └── notes.json                needed when there are photos: what each photo is for
```

Read every PDF in the folder and work out which is the Intake and which is the Discovery from its contents, not its file name.

**Never mix clients.** Every file must be about the same business. If a file is about a different business, stop and say so.

If there is no Discovery, continue using the Intake and record the gap in the brief. Do not create a Discovery. If there is no Intake, continue only if there is a Discovery, and treat tone and language as assumptions.

If a step's output already exists from an earlier run, overwrite it only if the client's files changed or the user asks for a fresh run.

## Setup

If `.venv` does not exist, run:

```
python -m venv .venv
.venv/Scripts/python -m pip install -r .claude/skills/make-ads/requirements.txt
```

Rendering uses the installed Google Chrome. If Chrome is missing, tell the user to install it.

**Photo sharpness.** Website photos are often small (under 1000 px), which looks blurry in a 1080x1920 ad. `render.py` therefore AI-upscales every photo an ad uses whose shorter side is under 1600 px, with Real-ESRGAN (`bin/realesrgan/`, bundled; it uses the graphics card through Vulkan, about 10 seconds a photo). The sharp copies are cached in `ads/<client-slug>/_hd/` and reused until the photo changes. Always keep the original photo in `images/`: never enlarge it yourself first, because upscaling an already-enlarged photo carries its blur through. If `render.py` warns that AI upscaling is not available, say so in your report. The upscaler sharpens edges and adds fine texture, so when a client sends real high-resolution photos (at least 1500 px), prefer those.

## Steps

Run each step in order. Read the prompt file, do what it says, and save the output to `ads/<client-slug>/`.

| Step | Prompt | Output |
|---|---|---|
| 1 Brief | `prompts/1_brief.md` | `1_brief.json` |
| 2 Angles | `prompts/2_angles.md` | `2_angles.json` |
| 3 Scripts and copy | `prompts/3_scripts.md` | `3_scripts.json` |
| 4 Creative spec | `prompts/4_creative.md` | `4_creative.json` |
| 5 Compliance | `prompts/5_compliance.md` | `5_compliance.json` |
| 6 Production | run the command below | `images/`, `videos/` |
| 7 Campaign plan | `prompts/7_campaign.md` | `7_campaign.json`, `approval.json` |
| 8 Meta launch | see Meta launch below | `8_meta_preview.json`, `8_meta_ids.json` |

To redo one ad or step, edit that step's file and rerun from there. Do not regenerate earlier steps.

## Style

Every ad follows the BizBhAI reference style described in `template/STYLE.md`: a dark base with soft glows, a small logo, short two-line captions that blur between 2-second beats, one hero card or device that builds up beat by beat, and a glowing pill CTA on the end card. Photo ads animate like the Dhriti Yog reference pack: the first photo full screen, then the photos in a white-ringed circle and an accent-bordered card, with fast diagonal sweeps between them. Steps 3 and 4 write to that format. If the user supplies new reference ads, study their frames and update `STYLE.md` and `template/ad.html` to match. Product ads that should get taps use the **click layout** (`"layout": "click"` at the top of `4_creative.json`): each piece fills the screen width over a blurred copy of itself and dissolves into the next with a slow zoom, sparkles twinkle on its real highlights, a warm light sweep crosses it, the opening caption pops in, and the end-card button shimmers. Videos render at 60 fps. See `template/STYLE.md`.

### Rules learned from client campaigns (Nov 2026)

Follow these in steps 3 and 4 and when checking the rendered frames.

- **Nothing under the platform's buttons.** Reels and Shorts cover the top 14% of the video (the "Sponsored" label and account name), the bottom 35% (caption, CTA bar, like and share icons) and about 6% at each side. Every headline, product name, button, website and phone number must sit inside the band between 14% and 65% of the height. Backgrounds may fill the whole frame. When you look at video frames, check this. If the template puts something important in those areas, fix the template, not just the one ad. Look ads are checked automatically: `render.py` warns "sits where Reels/Shorts cover it" for anything that strays out.
- **The picture matches the voice.** A product must be on screen when the voice names it, not after. Give each scene one voice line, and show in that scene what its line names. If a line lists several products, give each product its own scene and line, or show them all at once. Never ignore `render.py`'s "N script rows but M scenes" warning: it means voice and visuals will drift apart. In look ads, give each product a `cue` word from the line: `render.py` lands it as the voice says that word and lengthens a scene that is too short for its line.
- **Voice lines read smoothly.** Write full, natural phrases. No one-word lines, and no comma inside a short line.
- **Pronunciation.** In the Devanagari `voiceover_hi`, write brand names and English words in English letters, such as `WhatsApp`, not `व्हाट्सऐप`. The Hindi voice then says them the English way, while a transliterated brand name is often mispronounced. When unsure how a word will sound, make 5-6 spelling samples and let the user pick by ear.
- **Easy to read on a phone.** Text at least 19 px (on the 540 px-wide layout). No thin serif hairlines: serif headlines at weight 600 or more. No italics. Gold text only in bright, light tones. Small text in a bold sans-serif.
- **Every photo shown whole.** Never crop the jewellery. Set `photo_shape` to match the photos, and use only a gentle drift or zoom.
- **Variety across ads.** Each ad in a campaign should look different, not the same template with different words. Looks the user liked: a velvet-and-gold storyboard, cinematic noir (black, gold frame), bold pop (bright colours, big type) and a "how it works" WhatsApp chat on a phone. Looks the user rejected: ivory editorial with arches, and a numbered blush collection tour. Give each ad its own `look` in step 4 (`storyboard`, `noir`, `pop`, `chat`; see `prompts/4_creative.md`, Looks), each at most once per campaign. Only an angle that needs a rating, stat or checklist card, or has no photos, uses the standard template; vary its hero type.
- **WhatsApp ads look real.** Show a realistic phone (frame, status bar) and WhatsApp chat (bubble tails, ticks, times), not a flat mock-up.

## Production

```
.venv/Scripts/python .claude/skills/make-ads/tools/render.py ads/<client-slug>
.venv/Scripts/python .claude/skills/make-ads/tools/review.py
```

`render.py` refuses to run if `5_compliance.json` has `"status": "fail"` or if a banned claim from the brief appears in customer-facing text. Options: `--only <ad-id>`, `--images-only`, `--audio-only` (redo voice and music on existing videos without re-rendering), `--no-voice`, `--no-music`.

For a look ad (`"look"` in `4_creative.json`), `render.py` stops first if its data is incomplete and says what is missing. It makes the 9:16 video and a 9:16 still (a frame of the video) with `tools/looks.py`, and the 1:1 still with the standard template from the ad's `static`. A look video takes about two minutes to render. Edge voice lines are cached with their word timings in `.cache/voice/`, so a rerun gives the same voice and timing; the first run needs internet.

Videos get audio:
- **Voice:** a Hinglish voiceover from Microsoft Edge TTS (female `hi-IN-SwaraNeural` at natural speed and pitch, reading each scene's Devanagari `voiceover_hi`; chosen by the user in Nov 2026; needs internet). If `render.py` says "shorten it", shorten the line rather than speeding the voice up. Override with `"voice": {...}` at the top of `3_scripts.json`. Other engines: `"engine": "eleven"` (ElevenLabs built-in voices sarah, matilda, lily or alice; `ELEVEN_LABS_API` in `.env`) or `"engine": "gemini"` (`GEMINI_API_KEY`; the free quota is small, about a dozen lines a day).
- **Cloned voice:** add `"clone": "<recording path from the project root>"` to that `voice` object and every line is converted to the recording's voice by `tools/voice_clone.py` (OpenVoice V2, MIT licence, free, runs on the CPU). Use only a recording of someone who has agreed to be the ad's voice. A clean 10-30 s recording in one voice, without music, works best. It runs in its own environment, `.venv-voice` in the project root, which also holds the model, pip cache and temp files (never install to C:). Setup: create `.venv-voice` with Python 3.11; with TMP, TEMP, PIP_CACHE_DIR and HF_HOME pointed inside it, install `torch torchaudio` (CPU index), `git+https://github.com/myshell-ai/OpenVoice.git --no-deps`, then `librosa soundfile huggingface_hub unidecode eng_to_ipa inflect pypinyin jieba cn2an imageio-ffmpeg edge-tts`, and download `converter/config.json` and `converter/checkpoint.pth` from the Hugging Face repo `myshell-ai/OpenVoiceV2` into `.venv-voice/models/openvoice_v2/`.
- **Music:** `tools/music.py` generates an original, soft pad-and-bell track for each ad, so there is nothing to license. It plays quietly and dips while the voice speaks. The final mix is levelled to -16 LUFS.

Image ads are still pictures, so they have no sound.

`review.py` rebuilds `ads/index.html`, the review page for all clients.

Look at the rendered images and a few video frames before reporting. Fix anything clipped, overlapping or hard to read. Report any warnings from `render.py`.

## Images

- **Photo notes come first.** Before step 1, read `clients/<client-slug>/images/notes.json`. It says, for every photo, what it is for and what it is:

  ```json
  {
    "new-necklace.png": {
      "purpose": "New design launch",
      "own_ad": true,
      "source": "real photo | design render | AI concept",
      "notes": "anything else the ads should know"
    }
  }
  ```

  Website photos get their entries from the step above. If the file is missing, or a photo the client supplied has no entry, open the photo and write its entry yourself: `purpose` from what it actually shows (such as "Jewellery showcase"), `source` "real photo" (or "AI concept" if it plainly is one), and `own_ad` true only when the Intake or Discovery names it as a launch, new collection or event. Never guess a photo's purpose from its file name alone, and do not stop to ask.
- **`own_ad: true`** means the photo is a promotion of its own, such as a new design, a new collection or an event. Step 2 gives it a dedicated angle, built around that photo, in addition to the usual 3. That ad, and only that ad, uses the photo. `render.py` stops if any other ad uses it.
- **`own_ad: false`** means a general product photo. Step 4 may place it in any ad it suits.
- **Photos in `clients/<client-slug>/images/`:** an ad uses only the photos step 4 lists for it. An ad with no photos listed uses the no-photo design. Photos are never shared across ads automatically.
- **AI concepts:** a photo whose `source` is "AI concept" must carry a `photo_label` (such as "Concept image"), and replacing it with a real photo goes on the owner's list.
- **Logo:** before step 1, run `.venv/Scripts/python .claude/skills/make-ads/tools/intake_logo.py <client-slug>`. It reports a `logo` file in `images/` if there is one. If not, it saves every image embedded in the client's PDFs to `clients/<client-slug>/intake_images/`; open each, and if one is clearly the client's logo, save it as `clients/<client-slug>/images/logo.png`. The logo (PNG with a transparent background is best) appears on every ad and large on the end card; `render.py` trims its empty margins. Open the logo: if it already spells out the store name, set `brand.logo_has_name: true` in step 4 so it is shown alone and the name is not repeated beside it; if it is only a mark, set `false` so the name sits beside it. If there is no logo in `images/` or the intake, take it from the client's own website (see Client permission): run `.venv/Scripts/python -I .claude/skills/make-ads/tools/site_photos.py logo <website> --out <new scratchpad folder>`, open each candidate, and save the one that is clearly this client's own logo as `clients/<client-slug>/images/logo.png`. If there is no logo anywhere, the ads use a monogram badge of the first letter, and "Send your logo file (PNG, transparent background)" goes on the owner's list. Never make up a logo, and never take one from a site that is not the client's own.
- **No photos:** `render.py` uses the no-photo design of typography and line art. This is normal, not an error.

Use only images from that folder. Never show an AI-generated or borrowed picture as the client's actual product.

- **Product photos from the client's own website** are collected on every run (see Website colours and photos). So is the logo when the client did not supply one (see Client permission).
- **Product businesses need product ads.** Follow `prompts/2_angles.md`: a jeweller, for example, gets at least one showcase ad of the pieces themselves as well as ads about services and offers.

## Client permission

Every BizBhAI client has agreed that BizBhAI may use their business name, branding, logo and website content (photos included) in their ads. Never ask for this permission, never put it on the owner's list, and never label a photo because of where it came from. Use the client's own website photos and logo as theirs. This does not cover other brands' photos, AI concept images (still labelled "Concept image" so customers are not misled) or mock-ups (still "Illustrative example"), and it does not confirm prices or stock.

## Website colours and photos

Do this on every run, before step 1, whenever the sources give the client's own website. Use the client's main website, or the local site the user names, not a listing or marketplace page.

**Photos.** Run these for the site's main page, using a new empty folder in the scratchpad:

```
.venv/Scripts/python -I .claude/skills/make-ads/tools/site_photos.py collect <website> --out <scratchpad>/site-photos
```

The photos come best first. If the site marks pieces as bestsellers, trending or top rated, or shows star ratings, those come first, including pieces from a "Bestsellers" page linked from the main page; `sheet.png` marks them "* popular". If the site has no such marks, the photos keep the site's own order, and the showcase ads use the jewellery it offers, starting with what it shows first. Either way there is a showcase ad. `manifest.json` says which applied, and you say it in your report. If the main page has few product photos, rerun with `--also <category or collection page>`.

Open `sheet.png`, then open any photo you are unsure of. Keep only clean product shots: no people or celebrities, no logos of sub-brands or other companies, no text baked in, no watermarks. For each one you keep:

```
.venv/Scripts/python -I .claude/skills/make-ads/tools/site_photos.py prepare <photo> clients/<client-slug>/images --name <short-name>.jpg
```

Add each kept photo to `notes.json` yourself, with `"purpose": "Jewellery showcase"` or the like, `"own_ad": false`, `"source": "client website"`, and in `notes` the photo's address, the piece's name from `card_text` if the site gives one, its `signals` (such as "marked Bestseller" or "rated 4.6/5 from 1,203 reviews") and the `checked_on` date. Photos the client supplied come first and are never replaced. Add "Confirm the pieces shown are available" to `owner_must_confirm` (permission to use the photos is already given; see Client permission). If a file name or mark suggests a photo belongs to another brand, leave it out and say so, unless the user chose that site for a demo. If the site has no usable photos, say so in your report and continue without a showcase ad. `site_photos.py collect` reports each photo's resolution and marks small ones LOW-RES on `sheet.png`; prefer the largest usable photos, but small ones are fine because `render.py` upscales them. Report any photo the render still warns may look blurry.

**Colours.** Ad colours match the client's own website. During step 1, unless the client supplied colours or there is no website (for a fictional client, only a site the user names counts), run:

```
.venv/Scripts/python .claude/skills/make-ads/tools/site_colors.py <website> --out ads/<client-slug>/brand_colours.json --shot <scratchpad>/site.png
```

Open the screenshot and compare it with the `primary` and `secondary` the tool found. The tool reads only the page's styles, so it cannot see colours inside a logo image. If the logo or the site clearly has a brand colour the tool missed, or it picked a wrong one, rerun with `--primary #hex` and `--secondary #hex`. If the site cannot be read, use the reference palette and say so in your report.

## Meta launch

A normal `/make-ads` run stops after step 7 with a dry run:

```
.venv/Scripts/python .claude/skills/make-ads/tools/meta_launch.py ads/<client-slug>
```

It checks everything, saves the exact Meta requests to `8_meta_preview.json` and lists what is still needed. It creates nothing.

Going further needs a person at three points:

1. **Owner approval.** A person fills in `ads/<client-slug>/approval.json` after the owner approves the ads, budget and dates. Never fill it in yourself. Never mark anything as confirmed unless the user tells you, in this conversation, that the owner confirmed it, and record their name in `approved_by`.
2. **Account details.** A person fills in `clients/<client-slug>/meta.json`, and `META_ACCESS_TOKEN` is in `.env`.
3. **Go-live.** Only when the user asks for this client, in this conversation:

```
.venv/Scripts/python .claude/skills/make-ads/tools/render.py ads/<client-slug> --final
.venv/Scripts/python .claude/skills/make-ads/tools/meta_launch.py ads/<client-slug> --create
```

`--final` renders the approved ads without the draft banner into `final/`. `--create` builds everything in Meta, all paused, and spends nothing. Tell the user to check it in Ads Manager.

Only when the user then explicitly asks to switch it on, run `meta_launch.py ads/<client-slug> --go-live`. This spends the client's money, so confirm the client name, budget and dates with the user in the same message first. `--status` shows Meta's review status at any time.

**Several Meta campaigns.** `7_campaign.json` may add `extra_campaigns`, for example a WhatsApp campaign next to a website one. `meta_launch.py` dry-runs, creates, launches, checks status and updates all of them in one command. Each campaign saves its own IDs: `8_meta_ids.json`, then `8_meta_ids_2.json` and so on. `approval.json` holds the total Meta daily budget.

**Choosing which ads run.** Every ad made is listed in `7_campaign.json` with `"include": true` or `false`. Only ads switched on are checked, approved and sent to Meta; `ads/index.html` labels each one "In campaign" or "Not included". If a switch changes after the owner approved, the tools stop until the owner approves the new list. Never edit `approval.json` to make the lists match.

**Changing the budget or dates after `--create`.** The developer edits `daily_budget_inr`, `start_date` or `end_date` in both `7_campaign.json` and `approval.json`. When the user asks to update Meta, run `meta_launch.py ads/<client-slug> --update`, which only shows the change, and show the user the old and new budget, dates and maximum spend. Run `--update --yes` only after the user confirms that exact change in this conversation. Never edit `approval.json` to make an update pass. If the two files disagree, tell the user the client must approve the new figures first.

If a Meta call fails, report Meta's exact message. Do not retry with changed settings unless the user agrees.

## Google launch

Google works the same way as Meta, from `ads/<client-slug>/9_google.json`. Write it after step 7. It holds:
- **Search:** responsive search ads, at most 15 headlines of 30 characters and 4 descriptions of 90 characters per ad group, phrase keywords, negatives and callouts.
- **Demand Gen:** the final 9:16 videos (`final/videos/...`) as YouTube Shorts, with headlines of 40 characters, long headlines of 90 and descriptions of 90.

Both campaigns use the client's `final_url`, the dates and area from the campaign plan (`radius_km` around the shop, or `"countries": ["IN"]` for all of India; either way only people who are in the area, not people elsewhere searching about it), and the brief's banned terms.

```
.venv/Scripts/python .claude/skills/make-ads/tools/google_launch.py ads/<client-slug>             # dry run, creates nothing
.venv/Scripts/python .claude/skills/make-ads/tools/google_launch.py ads/<client-slug> --validate  # Google checks it, creates nothing
.venv/Scripts/python .claude/skills/make-ads/tools/google_launch.py ads/<client-slug> --create    # uploads Shorts, builds both campaigns PAUSED
.venv/Scripts/python .claude/skills/make-ads/tools/google_launch.py ads/<client-slug> --go-live   # spends money: same rules as Meta --go-live
```

The dry run saves the exact requests to `9_google_preview.json` and lists what is missing.

What Google needs:
- **BizBhAI, once, in `.env`:** `GOOGLE_ADS_DEVELOPER_TOKEN`, `GOOGLE_ADS_LOGIN_CUSTOMER_ID` (the manager account), `GOOGLE_ADS_CLIENT_ID` and `GOOGLE_ADS_CLIENT_SECRET`. Then run `google_launch.py --auth` to fill in `GOOGLE_ADS_REFRESH_TOKEN`.
- **Per client, in `clients/<client-slug>/google.json`:** `customer_id`, linked to BizBhAI's manager account, with billing set up by the client, plus `latitude` and `longitude` when the plan uses `radius_km`.
- **Shorts:** run `google_launch.py --auth-youtube` while logged in as the client's channel, so the videos upload as Unlisted. Alternatively, put each `youtube_id` in `9_google.json`.

The approval and go-live rules are the same as for Meta. If a Google call fails, report Google's exact message.

## Finish

Tell the user to open `ads/index.html`. List what the owner must confirm, the proposed budget and dates, and what the dry run says is still needed for launch.

## Rules

- All output is a draft. The banner stays on every ad until the owner approves it. Fictional demo clients can never be published.
- Do not publish to Meta or any public URL without explicit approval from the user. Fictional clients can never be launched; the tools refuse them.
- Never print, save or share the Meta access token.
