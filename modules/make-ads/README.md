# make-ads module

A Claude Code skill (`/make-ads`) that turns a client's Business Intake (and AI Discovery, if there is one) into ad angles, scripts, Meta copy, draft ad images and voiced 9:16 videos, a Meta campaign plan and a Google Ads plan. After the owner approves, it builds the campaigns in the client's Meta and Google Ads accounts, **paused**, and switches them on only when told to.

The skill itself is in [`.claude/skills/make-ads/`](.claude/skills/make-ads/): `SKILL.md` (the workflow Claude follows), `prompts/`, `template/` (the standard ad design), `tools/` (render, the four designed looks in `looks.py`, review, Meta and Google launch) and `docs/`.

## Setup (once per computer)

1. Install [Python 3.11+](https://www.python.org/downloads/), [Google Chrome](https://www.google.com/chrome/) (used to render the ads) and [Claude Code](https://claude.com/claude-code).
2. Open **this folder** (`modules/make-ads`) in Claude Code. It is the project root for the skill: `clients/`, `ads/` and `.env` all live here.
3. Install the Python packages (the skill also does this on its first run if `.venv` is missing):
   ```
   python -m venv .venv
   .venv/Scripts/python -m pip install -r .claude/skills/make-ads/requirements.txt
   ```
4. Copy `.env.example` to `.env` and fill in only the keys you need (Meta for Meta launch, Google for Google launch; the default voice needs no key). **Never commit `.env`.**
5. Optional, sharper photos: download the Windows build of `realesrgan-ncnn-vulkan` from the [Real-ESRGAN releases](https://github.com/xinntao/Real-ESRGAN/releases) and unzip it so the program is at `.claude/skills/make-ads/bin/realesrgan/realesrgan-ncnn-vulkan.exe` (with its `models` folder beside it). Without it, photos are used at their original size.
6. Optional, cloned voice: see "Voice" in `SKILL.md` (needs a separate `.venv-voice`).

Not in Git (see `.gitignore`): `.env`, `clients/`, `ads/`, `.venv/`, `.venv-voice/` and the upscaler in `bin/`. Keep real client files out of this repository.


You give the workflow a client's Intake (and Discovery, if you have one). It reads them, visits the client's own website for photos, logo and colours, and gives you draft ad images, videos, Meta copy and scripts. Every client has already given BizBhAI permission to use their name, branding, logo and website content in ads, so there is nothing to ask or confirm about that.

## 1. Make a folder for the client

Inside `clients`, create a folder named after the client. Use lowercase letters and dashes, with no spaces.

Example: `clients/maharani-jewellers`

## 2. Put the client's files in it

| File | Needed? | Notes |
|---|---|---|
| Business Intake PDF | Yes | Any file name is fine |
| AI Discovery PDF | Optional | Make it separately first. It gives better ads, because it adds competitors and customer questions. |
| Photos | Optional | Taken from the client's website automatically. Add extra ones in a folder called `images` (JPG, PNG or WEBP). |
| Logo | Optional | Taken from the intake or the website automatically. To use a specific file, put it in `images` and name it `logo`, such as `logo.png` |

The folder should look like this:

```
clients/maharani-jewellers/
├── intake.pdf
├── discovery.pdf
└── images/
    ├── logo.png
    ├── bridal-necklace.jpg
    └── gold-bangles.jpg
```

- **No images?** That's fine. The workflow takes photos and the logo from the client's website. With no website either, the ads use a design made of text and line art.
- **Photos added?** They are used first, before website photos.
- Use only the client's own photos: their website, their Instagram, or files they sent. Never another brand's.
- Small photos are fine: the workflow sharpens any photo under 1600 pixels with AI upscaling before making the videos. Real photos of at least 1500 pixels still look best. iPhone HEIC photos must be converted to JPG first.

## 3. Run it

Open the `modules/make-ads` folder in Claude Code and type:

```
/make-ads maharani-jewellers
```

The name must match the folder name exactly. Expect it to take several minutes.

## 4. See the results

Open `ads/index.html` in your browser by double-clicking it. For each ad you get:

- A square image and a vertical image
- A 15-17 second vertical video with a Hinglish voiceover and soft music. Each ad has its own designed look (velvet-and-gold storyboard, cinematic noir, bold pop, or a WhatsApp chat on a phone), and each product appears as the voice names it.
- Meta copy in English and Hinglish, and the video script

The ad files are in `ads/<client-name>/images` and `ads/<client-name>/videos`.

## 5. Change something

Just tell Claude Code what you want. For example:

- "Make the gifting ad's headline shorter for maharani-jewellers"
- "I added new photos for maharani-jewellers, redo the ads"
- "Use bridal-necklace.jpg in the bridal ad"
- "Give the gifting ad the noir look"

## 6. Launch on Meta

`/make-ads` also writes a proposed campaign: goal, budget, dates and area. You'll see it on the review page. Nothing is sent to Meta until a person completes these steps.

**One-time setup for BizBhAI**

1. In Meta Business Manager, create a system user with an access token that has `ads_management`, `pages_manage_ads`, `pages_read_engagement` and `pages_show_list`.
2. Add `META_ACCESS_TOKEN=<the token>` to the `.env` file in this folder. Never share this file.

**For each client**

1. The client gives BizBhAI's Business Manager access to their ad account and Facebook Page.
2. Fill in `clients/<client-name>/meta.json`: the ad account ID and Page ID. Add the shop's latitude and longitude only if the plan targets a circle around the shop (`radius_km`); a plan with `"countries": ["IN"]` shows the ads across India and needs no coordinates. Right-click the shop in Google Maps to copy them.
3. After the owner approves the ads, budget and dates, fill in `ads/<client-name>/approval.json`. Set each confirmation to `true` only once the owner has actually confirmed it.
4. Tell Claude Code: "Create the Meta campaign for <client-name>." This builds everything in the client's account, **paused**. It spends nothing. Check it in Ads Manager.
5. Tell Claude Code: "Go live for <client-name>." Meta reviews the ads, then they run on the planned dates.

To check progress later, ask: "What's the Meta status for <client-name>?" It also warns if Meta's budget or dates differ from the files.

**Changing the budget or dates**

1. Get the client's approval for the new figures.
2. Change `daily_budget_inr`, `start_date` or `end_date` in **both** `ads/<client-name>/7_campaign.json` and `ads/<client-name>/approval.json`. Budgets are in rupees.
3. Tell Claude Code: "Update the Meta budget for <client-name>." It shows the change, such as ₹500 → ₹700 a day and the new maximum spend, and changes nothing yet.
4. Reply to confirm, and it applies the change in Meta. Each change is recorded in `8_meta_ids.json`.

If only one file is changed, it refuses, because the client must approve the new figures. Once a campaign has started, its start date can't be moved, but the budget and end date can.

The tools refuse to launch if anything is missing, if the budget or dates differ from what the owner approved, or if the client is a fictional demo.

## 7. Launch on Google (Search ads and YouTube Shorts)

This works like Meta. The Google plan is in `ads/<client-name>/9_google.json`. Every field you need is listed in `.env.example` (copy it to `.env`), with a note on where to get it.

**BizBhAI, once:**
1. **Manager account.** Create a Google Ads manager account (MCC) at ads.google.com/home/tools/manager-accounts. Put its ID in `GOOGLE_ADS_LOGIN_CUSTOMER_ID`.
2. **Developer token.** In the manager account, go to **Admin → API Center**. Copy the developer token into `GOOGLE_ADS_DEVELOPER_TOKEN` and apply for **Basic access**. Google takes a few days to approve it, and until then it only works on test accounts.
3. **Login client.** In Google Cloud Console, create a project and enable **Google Ads API** and **YouTube Data API v3**. Then go to Credentials, create an **OAuth client ID** of type *Desktop app*, and copy the ID and secret into `GOOGLE_ADS_CLIENT_ID` and `GOOGLE_ADS_CLIENT_SECRET`.
4. **Log in.** Tell Claude Code: "Log in to Google Ads". It runs `google_launch.py --auth`, a browser login as BizBhAI, and fills in `GOOGLE_ADS_REFRESH_TOKEN` itself.

**Per client:**
1. The client accepts BizBhAI's manager-account link request in their Google Ads account and adds a payment method.
2. Fill in `clients/<client-name>/google.json` with the customer ID (123-456-7890), plus latitude and longitude for a circle-around-the-shop plan.
3. For the YouTube Shorts, tell Claude Code: "Log in to YouTube for <client-name>". This runs `--auth-youtube` while you're logged in as the client's channel, and the videos then upload themselves as Unlisted.

**Then:** say "Create the Google campaigns for <client-name>" to build them paused, at no cost. Say "Go live on Google for <client-name>" to switch them on. "What's the Google status for <client-name>?" shows Google's review of each ad.

## Before running any ad

Every ad has a DRAFT banner until the owner approves it. The review page lists what the owner must confirm for each client. Do not remove the banner or run an ad before that is done.

## If something goes wrong

| Message | What to do |
|---|---|
| "Stopped: banned terms found" | An ad makes a claim the client hasn't confirmed. Ask Claude Code to fix it, or get the owner to confirm the claim. |
| "uses photos not in the images folder" | A photo was renamed or removed. Put it back, or ask Claude Code to pick another. |
| "may look blurry" | Ask the client for a larger photo. |
| "sits where Reels/Shorts cover it" | Some text would be hidden by Instagram or YouTube buttons. Ask Claude Code to shorten it. |
| "a look ad needs exactly one voice line per scene" | Ask Claude Code to fix the script for that ad. |
| "skipped ... use JPG, PNG or WEBP" | Convert that file to JPG. |
| A file is about a different business | Each client's folder must contain only that client's files. |
