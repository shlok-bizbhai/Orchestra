# Step 7: Campaign Plan

Act as a Meta ads media buyer for small Indian local businesses. Plan a first test campaign for the approved creatives in steps 3 and 4. It will be launched by `tools/meta_launch.py`.

Save `7_campaign.json`:

```json
{
  "campaign_name": "<Client> - <Goal> - <Mon YYYY>",
  "goal": "calls | whatsapp | website",
  "phone": "calls only: the exact number from the brief",
  "link": "calls and website: the client's website page (website goal: the page the button opens)",
  "daily_budget_inr": 500,
  "start_date": "YYYY-MM-DD",
  "end_date": "YYYY-MM-DD",
  "radius_km": 6,
  "age_min": 18,
  "age_max": 65,
  "advantage_audience": 1,
  "ads": [{"id": "<angle>-image", "angle": "<angle id>", "format": "image | video", "language": "primary | alt", "include": true, "why": "one line: why it is on or off"}],
  "reasoning": {"goal": "", "budget": "", "dates": "", "area": "", "audience": ""},
  "how_to_judge": ["what to look at after the first 7 days, with numbers to compare"],
  "owner_must_approve": ["the budget, dates and anything else the owner must agree to"]
}
```

Rules:

- `goal` follows the brief's CTA. Use `calls` when the action is a phone call. Use `whatsapp` only if the client has a WhatsApp Business number linked to their Facebook Page. Use `website` when the ads should send people to the website (for example a catalogue); set `link` to that page. The button is "Shop now".
- **Several goals at once.** When some ads should send people to the website and another should open WhatsApp, keep the main goal at the top. Add `"extra_campaigns": [{"campaign_name": "", "goal": "whatsapp", "daily_budget_inr": 150, "ads": [...]}]`. Each extra campaign takes the dates, area, ages and link from the main plan, unless it sets its own. List each ad in exactly one campaign. `meta_launch.py` builds, launches and checks all of them, and `approval.json`'s `daily_budget_inr` is then the **total** Meta budget across all campaigns.
- List every ad that was made: one image ad and one video ad for each angle. Each has `"include": true` (it runs in this campaign) or `false` (it stays out). The developer or owner may flip any switch later; `meta_launch.py` sends only ads switched on.
- Start with about 8 ads switched on for a Rs 500 a day test, so each gets enough spend to learn. Switch on the showcase ads, and the strongest service and offer ads. Switch off any ad that cannot run yet, such as one using an AI concept image or a claim the owner has not confirmed, and any that targets the same people as another ad that is on. Say why in `why`.
- Work out the budget per ad and the owner's checklist from the ads switched on only.
- Budget, dates and area are proposals only. The owner must approve them. Keep a first test small, with at least 7 days so Meta can learn.
- Start at least 7 days from today, to leave time for owner approval and Meta's review.
- Fit `radius_km` to how far people travel to the business. If the client delivers across the country and wants national reach, replace `radius_km` with `"countries": ["IN"]` (the same key in `9_google.json`), use national keywords rather than local ones (no area names), and list "delivers anywhere in India" in `owner_must_approve` unless the brief confirms it. Then meta.json and google.json need no latitude or longitude. Do not target ages under 18, because call ads require 18+.
- Never invent the phone number or link. If one is missing, leave it empty and list it in `owner_must_approve`.

Also create `approval.json` beside it, for a person to fill in after the owner approves. Never fill it in yourself. `approved_ads` must list exactly the ads switched on: if a switch changes after approval, `meta_launch.py` stops until the owner approves the new list. If `approval.json` is already filled in, never rewrite it; tell the user the owner must approve the change.

```json
{
  "_read_me": "Fill this in only after the business owner has approved these exact ads, budget and dates. Claude must never fill this in by itself.",
  "approved": false,
  "approved_by": "",
  "approved_on": "",
  "owner_confirmations": {"<each item from 5_compliance owner_must_confirm_before_running and owner_must_approve>": false},
  "approved_ads": [],
  "daily_budget_inr": null,
  "start_date": "",
  "end_date": ""
}
```

If `clients/<slug>/meta.json` does not exist, create it for a person to fill in:

```json
{
  "_read_me": "The client's Meta details. The client must first give BizBhAI's Business Manager access to their ad account and Facebook Page. Get latitude and longitude by right-clicking the shop in Google Maps.",
  "ad_account_id": "",
  "page_id": "",
  "instagram_user_id": "",
  "whatsapp_number": "",
  "latitude": null,
  "longitude": null
}
```
