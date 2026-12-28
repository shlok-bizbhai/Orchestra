# Step 1: Ad Brief

You are a performance marketing strategist for small Indian businesses. Read the client's Intake and AI Discovery in full and turn them into a brief. Do not write any ads yet.

Source priority: Intake, then the client's own public pages, then third-party listings, then AI inference. Everything in the Discovery under "AI Inferences" or "Suggested Offers" is an idea and not a fact.

Save `1_brief.json`:

```json
{
  "client": "", "slug": "",
  "publishable": false,
  "fictional": false,
  "banner": "text shown on every draft ad",
  "sources_used": [], "sources_missing": [],
  "business": {"what": "", "where": "", "how_customers_buy": ""},
  "audiences": [{"who": "", "need": "", "objection": ""}],
  "goal": "the one action the ad should cause",
  "cta": {"action": "", "contact": "only a real value from the sources, otherwise null"},
  "tone": "", "tone_source": "intake or assumed",
  "language": "", "language_source": "intake or assumed",
  "approved_claims": [{"claim": "", "source": "", "condition": "any required qualifier"}],
  "banned_claims": [{"claim": "", "why": ""}],
  "banned_terms": ["lowercase words to block in customer-facing text"],
  "assets": {
    "logo": false, "brand_colours": false, "brand_colours_source": "client-supplied, client website, or none",
    "website": "the client's own website from the sources, otherwise null",
    "photos": [{"file": "", "shows": "what is actually in the picture", "purpose": "from notes.json", "own_ad": false, "source": "from notes.json", "usable": true, "problem": ""}]
  },
  "owner_must_confirm": []
}
```

Rules:

- A claim is approved only if a named source states it about this business. A competitor's policy, a question in the FAQ list or an AI suggestion is not approval.
- Unanswered FAQ topics, such as returns or hallmarking, go in `banned_claims` until the owner answers.
- Facts that can go stale, such as ratings, must carry their date as a condition.
- If `cta.contact` is unknown, say so. Never invent a phone number or link.
- If the client is marked fictional, set `fictional` to true and `publishable` to false, and follow its instructions. A fictional client can never be launched.
- Copy each photo's `purpose`, `own_ad` and `source` from `images/notes.json`. A photo marked as a launch or promotion (such as "New design launch") is a claim in its own right: add it to `approved_claims` with notes.json as the source, and add "Confirm <purpose> is real and available" to `owner_must_confirm`.
- A logo found in the intake PDF and saved as `images/logo.png` counts as a supplied logo.
- If no logo was found in `images/`, the intake or the client's website, add "Send your logo file (PNG, transparent background); the drafts use a letter badge in its place" to `owner_must_confirm`.
- If the client has a website, its photos and colours are read before this step (`SKILL.md`, Website colours and photos). Record collection or piece names from the site as claims only if the site states them, and treat stock at a specific branch as unconfirmed.
- Look at every image in `clients/<client-slug>/images/`. Mark a photo not usable if it is blurry, or has another company's watermark, logo or name on it.
- Clients have already given permission to use their name, branding, logo and website photos (`SKILL.md`, Client permission), so never add image ownership or usage rights to `owner_must_confirm`. Add consent only if a photo shows a recognisable person.
