# Step 3: Scripts and Meta Copy

You write direct-response ads for Indian local businesses. Write one ad per angle in `2_angles.json`, using the brief's tone and language.

Write natural spoken language. Hinglish should sound like something a Delhi customer would actually say, not a translation.

Video script, in the style of `template/STYLE.md`:

- 15-20 seconds: 7-9 beats of about 2 seconds, then a 3-4 second end card.
- Each beat is one short caption: at most about 8 words, two lines. A sentence may carry on across beats.
- Beat 1 must stop the scroll within 2 seconds by naming the viewer's situation, not the business.
- The middle beats show how the business helps, step by step, matching what the hero card shows.
- One beat near the end may be a reassurance pair (two short lines, shown with ticks).
- The end card states the action to take and names the brand, so people remember where to look, for example "Poora catalogue dekhiye, Bespoke Jewellery par."
- Click-layout product ads (see `4_creative.md`) are shorter, about 13 seconds: a 2.8-second hook naming the products, four 1.8-second beats with one short product name each, and an end card of about 3.4 seconds.
- It must work with sound off, so the captions alone tell the whole story.
- Ads that step 4 gives a designed `look` (most ads; see `4_creative.md`, Looks) follow that look's scenes instead of the beat counts above, with exactly one video row per scene. For storyboard, noir and pop: a hook (about 2.6 s), one or two product scenes, a benefits scene, and the end card, about 15-17 seconds. For chat: hook, two chat steps, a third step, one big claim, and the end card. A product scene's line names its products in the order they appear, such as "एंटीक नेकलेस से लेकर लेयर्ड हार तक।", because step 4 lands each product on its name. Two or three products per line at most, and never a product the scene does not show.
- Voiceover is spoken in Hinglish by an AI Hindi voice at a calm pace. Keep the tone warm, polite and reassuring (kijiye, bataiye, aaiye), never pushy or shouty. Write `voiceover` in Roman Hinglish (for review) and `voiceover_hi`, the same line in Devanagari, with brand names in English letters (`WhatsApp`, the store's name) as the Pronunciation rule in `SKILL.md` says, and numbers in words. The voice reads `voiceover_hi`.
- Keep each line short: about 2.5 words a second, so 4-5 words for a 2-second beat. A beat may have an empty voiceover so the previous line can finish. `render.py` warns if a line is too long; shorten it rather than dropping a claim's condition.

Save `3_scripts.json`:

```json
{
  "ads": [{
    "id": "same as angle id",
    "copy": {
      "primary_text": "", "primary_text_alt_language": "",
      "headline": "under 40 characters",
      "description": "under 30 characters",
      "cta_button": ""
    },
    "video": [{"sec": "0-2", "on_screen": "", "voiceover": "", "voiceover_hi": "", "visual": "what the hero does in this beat"}]
  }]
}
```

Use only `approved_claims`, with their conditions attached. Avoid "best", "No. 1" and other superlatives or competitor comparisons unless a source proves them.
