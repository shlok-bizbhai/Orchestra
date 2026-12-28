# Step 2: Ad Angles

Using only `1_brief.json`, pick the 3 strongest angles to test. Each must be a different reason to act, not a rewording of the same one.

For every photo in the brief with `own_ad: true`, add one more angle dedicated to that photo's `purpose` (for example, a new design launch). The photo is the hero of that angle, which is in addition to the 3. Set `"photo": "<file name>"` on that angle. Do not build any other angle around that photo.

If the business sells physical products, such as jewellery, and there are usable product photos, also add showcase angles: the pieces themselves are the ad, one piece per beat. These are in addition to the 3, so the ads are not all about services and offers.

- Make one showcase angle per type of piece (such as bridal, diamond, everyday or gifting) that has at least 4 usable photos, up to 3 showcase angles. If no type has 4, make one showcase from the best photos overall.
- Use the photos best first: the pieces the site marks as bestsellers, trending or top rated come first. If the site has no such marks, use the jewellery it offers, starting with what it shows first.
- A showcase ad may say "Bestseller", "Trending" or a rating only if the site states it for that piece, with the date it was seen, the same as any rating. Otherwise "popular" only decides which pieces to show; never claim it.
- Showcase ads say only what the sources say about each piece.

For each angle, name one audience and one objection, and build it on at least one approved claim. An angle that needs a banned claim is rejected.

Save `2_angles.json`:

```json
{
  "angles": [{
    "id": "short-kebab-id",
    "name": "",
    "audience": "",
    "insight": "what this person feels or wants, in one sentence",
    "promise": "what the ad offers them",
    "proof": ["approved claims used"],
    "why_it_might_win": ""
  }],
  "rejected": [{"idea": "", "why": ""}]
}
```

Record ideas you rejected and why. The owner may unlock them by confirming a fact.
