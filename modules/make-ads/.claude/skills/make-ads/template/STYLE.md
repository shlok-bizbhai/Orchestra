# Ad style

The look follows two BizBhAI reference ads ("for website" and "for WhatsApp business", studied in November 2026). This file and `ad.html` record everything taken from them, so the videos are no longer kept. The photo animation follows a later reference, the Dhriti Yog ad pack ("BizBhai-Adss", v4, studied November 2026); only its photo moves were taken, nothing else.

## The look

- **Background:** very dark base with three large soft glows: the main glow behind the hero, a second in the top right and a faint third in the bottom left. A few faint specks drift upwards. Nothing busy.
- **Draft label:** a small outlined pill in the top left, grey, uppercase, letter-spaced. Never a heavy bar.
- **Logo and store name:** a clear lockup centred near the top: the client's `logo` file first (people recognise the mark before they read the name), then the name in large spaced capitals with the accent word (such as "Jewellers") on a small line between thin rules. A logo that already spells out the name (`brand.logo_has_name`) is shown alone, a little taller, so the name is not repeated. A logo that would vanish against the ad's base colour (a dark logo on a dark ad) is shown on a small white plate; `render.py` decides this from the logo's colours. Without a logo file, a round monogram badge with the first letter stands in for the logo. It is about 100 px tall on 9:16 and larger again on the end card.
- **Captions:** bold, rounded sans (Outfit), two lines at most, centred under the logo. One to three key words are in the accent gradient. Each beat's caption rises in on the cut with a light blur and lifts away in the last quarter-second before the next, so there is never an empty gap.
- **Hero:** one device or card in the middle that tells the story and builds up beat by beat: a chat filling with messages, a rating card whose stars fill, a checklist ticking off, an offer card, or the product photos. It stays on screen until the end card. Photos move as in the Dhriti Yog reference pack (see Motion): full screen on the first beat, then a ringed circle and a bordered card, joined by diagonal sweeps.
- **"Illustrative example" chip** beside any mock-up (chat, checklist) so nobody mistakes it for a real screen.
- **Reassurance beat:** two short lines with circled ticks, such as "Done for you / No tech skills needed".
- **End card:** the hero eases away while the end card is already arriving (no empty frame). A short line, the big logo, a thin divider, one line saying what the business is, then a glowing gradient pill button with an icon, sized to its text. Contact and any condition sit in small text underneath.
- **Images (1:1 and 9:16):** logo, headline, the hero in its finished state, then the CTA pill.

## Motion

All timings live in `T` at the top of the script in `ad.html`. Entrances decelerate (ease-out quart) and land within about 0.4 s; exits and photo dissolves use ease-in-out. Photo videos follow the photo moves of the Dhriti Yog reference pack (BizBhai-Adss, v4): the first beat's photo fills the whole screen behind a soft dark fade, with a slow push-in; after that the photos alternate between a circle with a white ring and a rounded card with an accent border, two beats each. A change of shape is covered by a fast diagonal sweep in the accent colours (about 0.5 s, fully covering the cut), after which the new shape pops in with a slight overshoot. A new photo in the same shape dips and springs in. Every photo keeps a slow push-in. Still images keep the plain photo card. Elements turn solid before they finish moving, so a phone or card never looks see-through. The first caption and the hero are already arriving on frame 0. Once the CTA lands it breathes gently (under 3% scale).

## Rhythm

- 15-20 seconds, 7-9 beats of about 2 seconds, plus a 3-4 second end card.
- A sentence may carry on across beats ("We set up your WhatsApp Business," → "with greeting messages and quick replies.").
- Voice and soft music run throughout. A beat may have no voiceover, so the previous line can finish.

## Colour

Colours are tokens in `4_creative.json` `palette`: `base`, `glow`, `glow2`, `glow3`, `ink`, `accent`, `accent2`, `muted`, `card`, `cta_ink`. **The colours match the client's website**, in this order:

1. Colours the client supplied, or a scheme the user asks for.
2. Colours from the client's own website, read with `tools/site_colors.py` (see `SKILL.md`). The layout stays dark as described above: the website's colours become the glows, the accent gradient and the tint of the base, even if the website itself is light.
3. No website, a site that cannot be read, or a fictional client: the reference palette exactly.

```json
{"base": "#0a0f1e", "glow": "#1d5fe0", "glow2": "#1aa0b4", "glow3": "#4a2f8f", "ink": "#f4f6fb",
 "accent": "#3b8cff", "accent2": "#36c6e0", "muted": "#8b93a7", "card": "#131a2c", "cta_ink": "#ffffff"}
```

Do not choose "industry" colours (such as gold for a jeweller) on your own.

## "Click" layout (optional)

Set `"layout": "click"` at the top of `4_creative.json` for ads whose job is to get taps (added November 2026 for Bespoke Jewellery). Videos only; images keep the standard look.
- Each product fills the full width over a blurred, darkened copy of itself. A new product pops in slightly large with a soft flash, then pushes in slowly.
- Smaller logo up top, bigger and bolder captions (88 px).
- A tap bar from each ad's `tap_bar` text, such as "Poora catalogue · *neeche tap karein*", stays on screen from 0.5 s until the end card, with a bobbing down-arrow pointing at the platform's own button. It is a label, not a fake button.
- Smooth motion at 60 fps: products dissolve into each other (0.55 s) and keep one continuous slow push-in, so nothing stops or jumps; the blurred backdrop moves at half speed for depth.
- CTR effects, kept subtle: three sparkle glints per beat twinkle on the photo's real highlights (found by `render.py`, `photoGlints`); a warm light sweep crosses each piece once per beat; the opening line pops in with a slight bounce; a shimmer crosses the end-card button every 1.8 s. (A 3D sway with light-following glints was tried in Nov 2026 and rejected.)
- The tap bar (`tap_bar`) is optional and off for Bespoke, as it covered the jewellery.
- Shorter rhythm: a 2.8 s hook, 1.8 s product beats, a 2.8 s end card (about 13 s in total).
