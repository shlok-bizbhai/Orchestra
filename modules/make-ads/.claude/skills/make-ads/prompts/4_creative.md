# Step 4: Creative Spec

Convert `3_scripts.json` into the spec that `tools/render.py` draws: each ad either in its own designed look (`tools/looks.py`, see Looks below; preferred) or with the standard template `template/ad.html`. Read `template/STYLE.md` first: the ads must look like the BizBhAI reference ads.

Save `4_creative.json`:

```json
{
  "banner": "from the brief",
  "palette": {"base": "#", "glow": "#", "glow2": "#", "glow3": "#", "ink": "#", "accent": "#", "accent2": "#", "muted": "#", "card": "#", "cta_ink": "text colour on the accent gradient: #fff on dark accents, near-black on light ones such as gold"},
  "palette_note": "client-supplied, from the client's website, or the reference palette",
  "brand": {"name": "business name, shown beside the logo (or the monogram badge when there is no logo)", "accent": "one word of the name shown in the accent colour", "logo_has_name": "true if the logo image already spells out the name (it is then shown alone), false if it is only a mark; leave out when there is no logo"},
  "ads": [{
    "id": "",
    "hero": {"type": "photo | chat | rating | stat | checklist", "...": "fields for that type, below"},
    "label": "Illustrative example (for chat and checklist mock-ups), or empty",
    "photos": ["photo hero only: file names from the images folder"],
    "photo_focus": "optional: where the subject sits in the photo, such as 50% 30%",
    "photo_label": "optional: small label kept on the photo, such as Concept image",
    "photo_shape": "optional, 9:16 only: portrait (default), square or landscape. Match the photos, so small ones are not cropped hard",
    "static": {"headline": "", "checks": [], "cta": "", "contact": "", "fine": ""},
    "scenes": [
      {"dur": 2.2, "headline": "caption with *accent* words", "fine": ""},
      {"dur": 2.2, "checks": ["Line one", "Line two"]},
      {"dur": 3.8, "end": true, "headline": "", "service": "what the business is, one line", "cta": "", "contact": "", "fine": ""}
    ],
    "ai_visual_prompt": "for later use with an image tool: scene and mood only, no product claims and no text"
  }]
}
```

## Looks: a designed template per ad (preferred)

Give each ad its own `look`, so no two ads in a campaign look alike. `render.py` then draws that ad with `tools/looks.py` instead of `template/ad.html`:

| look | what it looks like | best for |
|---|---|---|
| `storyboard` | velvet and gold: a framed photo per product with a numbered name plate | bridal, premium collections |
| `noir` | cinematic black and gold, letterbox bars, numbered product cards | everyday or signature pieces |
| `pop` | bold pink and yellow, big type, quick product cuts with labels | gifts, offers, younger buyers |
| `chat` | cream "how it works": a realistic phone with a WhatsApp chat, steps and a WhatsApp button | talk-first or WhatsApp angles |

Use each look at most once per campaign, in the order that suits the angles. Use the standard template (the `hero` ads above) only for an angle that needs a rating, stat or checklist card, or that has no photos.

A look ad has `look`, `photos` (every photo it shows), `static` (for its 1x1 image, which the standard template draws), and `scenes`, each with a `kind`. There is no `hero`. Optional: `eyebrow` (small caps line over storyboard products, such as "THE BRIDAL EDIT"), `thumb` (the second of the video used as its 9x16 still; by default a good frame is picked), `theme` (the 1x1 image's template theme) and `photo_label` (kept on every photo of the ad, such as "Concept image" for an AI concept photo; see Photos).

Kinds, in the order they usually come:

- `hook` (all looks): `headline` (two lines at most; pop's big type takes three short lines), and `photo` (storyboard, noir, pop). The chat look shows up to three `photos` and an optional `pill` such as "Pehle baat, phir order".
- `photo` (pop only): `headline`, `photo` and an optional round `sticker` ("Poora|catalogue|online").
- `products` (storyboard, noir, pop): `items`, 1-5 of `{"name": "*Antique* necklace", "photo": "file.jpg", "cue": "एंटीक"}`. Pop also takes a `headline` above the cards. Keep names to one to three words.
- `benefits` (storyboard, noir, pop): `headline` (one short line, two to four words) and up to four `tiles` of `{"icon": "home | chat | lang | tag | check | clock | truck | gift | star | shield | phone", "title": "Order from home", "sub": "Ghar baithe"}`. Only approved claims. Noir also takes a background `photo`.
- `chat` (chat look): `headline` (shown as a numbered step) and `messages`, `[{"from": "customer | business", "text": "", "photo": "optional: a photo sent in the chat"}]`. Consecutive chat scenes share one phone and the chat continues. Only show replies the business could truly send.
- `step` (chat look): `headline` (the next numbered step), an optional `photo` and up to three `pills` of `{"icon", "text"}`.
- `claim` (chat look): one big promise on a green screen: `line` ("WhatsApp par"), `big` ("24/7"), `sub` and `small`. Only an approved claim.
- `end` (all looks, always last): `headline`, `cta`, then for storyboard, noir and pop `link` (the website, or the WhatsApp number) and optional `area` ("Lajpat Nagar, Delhi") and `photos` (three for the collage); for chat `contact` ("WhatsApp: +91 … · 24/7"). The link shows a WhatsApp icon if it says WhatsApp ("WhatsApp +91 …"), a phone icon for a plain number, else a link icon; `link_icon` (`wa`, `phone`, `link`) overrides it. Use the chat look only for a client with a WhatsApp number.

How it times itself:

- One script row per scene (see `3_scripts.md`). `render.py` stops if the counts differ.
- `cue` is a word copied exactly from that scene's `voiceover_hi`. The item lands on screen just before the voice says it, using the voice's own word timings. Give every item a cue, in the order the line names them. Without a cue, items are spaced evenly through the scene.
- `dur` is optional. `render.py` lengthens any scene whose voice line needs more time, so lines are never sped up or cut. Typical: hook 2.4-2.8, a products scene 3.4-4.4, benefits 3.0, end 3.4 seconds.
- All text, buttons, names and contact lines are kept inside the area Reels and Shorts leave uncovered, and photos are shown whole. A headline that is too long is set smaller automatically (`render.py` prints a note); shorten it if the note keeps coming.
- Headlines use `*accent*` words as usual, and `|` for a line break.

```json
{"id": "bridal-sets", "look": "storyboard", "eyebrow": "THE BRIDAL EDIT",
 "photos": ["necklace-a.jpg", "necklace-b.jpg", "choker.jpg"],
 "static": {"headline": "Bridal sets, *ordered from home*", "cta": "See the catalogue", "contact": "example-jewellers.in"},
 "scenes": [
  {"kind": "hook", "headline": "Bridal sets, | *ghar baithe dekhiye*", "photo": "necklace-a.jpg"},
  {"kind": "products", "items": [{"name": "*Antique* necklace", "photo": "necklace-b.jpg", "cue": "एंटीक"},
                                 {"name": "*Choker* set", "photo": "choker.jpg", "cue": "चोकर"}]},
  {"kind": "benefits", "headline": "Shopping, *ab aasaan*", "tiles": [{"icon": "home", "title": "Order from home", "sub": "Ghar baithe"},
                                                                    {"icon": "chat", "title": "WhatsApp 24/7", "sub": "Kabhi bhi poochiye"}]},
  {"kind": "end", "headline": "Poora catalogue dekhiye, | *Example Jewellers par*", "cta": "See the catalogue →",
   "link": "example-jewellers.in", "area": "Lajpat Nagar, Delhi", "photos": ["necklace-b.jpg", "necklace-a.jpg", "choker.jpg"]}]}
```

The store name and logo come from `brand`: the logo file is used when there is one; set `"brand": {"wordmark": true}` to show the name as an elegant typographic wordmark instead (split at `brand.accent`).

## Scenes (standard ads)

- One scene per beat in `3_scripts.json`, in the same order, so the voiceover lines up. The last scene is the end card (`"end": true`).
- Wrap one to three words of a caption in `*asterisks*` to show them in the accent gradient.
- Durations: about 2-2.4 seconds per beat and 3.5-4 for the end card. Total 15-20 seconds.
- For product showcase ads meant to get taps, set `"layout": "click"` at the top of the file (see `template/STYLE.md`) and use the shorter rhythm in `3_scripts.md`. An optional `tap_bar` per ad adds a "tap below" label; leave it out when it would cover the product.
- A condition on a claim goes in `fine` on every scene that shows the claim, and on the image (`static.fine`) and the end card if they show it.
- The end card CTA is short and names the action: "Call +91 …", or "Message us on WhatsApp" only if the brief has a WhatsApp number.

## Hero types (standard ads)

Each hero builds up beat by beat: give each part an `at`, the 0-based scene index where it appears. Choose the type that best shows the angle.

Pacing: something on the hero should change in every beat, starting with the first. Never leave a phone or card sitting empty for a whole beat: the first chat message, tick or chip belongs on scene 0 (`"at": 0`) when the opening caption sets it up.

- `photo`: the product photos, animated as in `template/STYLE.md`. Beat 1 shows its photo full screen behind the captions; beats 2-3 show theirs in a circle with a white ring; beats 4-5 in a card with an accent border; and so on, with a diagonal sweep at each change of shape. Uses `photos`.
- `chat`: a phone showing a chat with the business. `{"title": "business name", "subtitle": "online", "messages": [{"from": "customer | business", "text": "", "tag": "optional label on a business reply", "at": 0}]}`. Only show replies the business could truly send, using approved claims.
- `rating`: a review card. `{"source": "Google reviews", "score": "4.7", "stars": 4.7, "count": "from 5,619 reviews", "note": "As seen on <date>", "at": 1, "chips": [{"text": "Polite staff", "at": 2}]}`.
- `stat`: an offer card with one big number. `{"eyebrow": "", "flow": [{"text": "Old gold", "at": 0}, {"text": "New jewellery", "at": 1}], "value": "0%", "label": "deduction", "note": "Conditions apply", "value_at": 2}`.
- `checklist`: a to-do card that ticks off. `{"title": "", "items": [{"text": "", "done_at": 1}, {"text": "", "highlight_at": 2, "note": "the step the business helps with"}]}`.

Mock-ups (chat, checklist) need `"label": "Illustrative example"`. A rating or stat card shows real figures, so it needs no label, but must carry its condition or date.

## Photos

- A photo with `own_ad: true` goes only in the ad for its dedicated angle, with `"hero": {"type": "photo"}`. Never put it in any other ad; `render.py` stops if you do.
- Photos with `own_ad: false` may be a photo hero in any ad they suit. List only usable ones. The video moves to the next photo with each scene, so beat 1 gets the first photo listed, beat 2 the second, and so on (the list repeats if it is shorter). Put first the photo that looks best full screen: a rich, close shot that fills the frame. Photos for circle beats should have the piece in the centre, because the circle crops the corners. Set `photo_focus` if the piece sits off-centre. One photo is fine: it still moves through all three shapes.
- Ads without photos use one of the other hero types. Do not add a photo just to fill space.
- A photo whose `source` is "AI concept" needs `"photo_label": "Concept image"`. A design render takes "Design render".
- A showcase ad lists one photo per beat, in order, and each beat's caption names the piece on screen. A photo from the client's own website or images folder is the client's own and needs no `photo_label`.
- A photo must not contradict the ad. For example, do not use a silver piece in an ad about gold.

## Colour

Follow the order in `template/STYLE.md`: client-supplied colours, then the `palette` from `ads/<client-slug>/brand_colours.json` (the client's website), then the reference palette. Do not pick colours to suit the industry. Say which palette you used and where it came from in `palette_note`.
