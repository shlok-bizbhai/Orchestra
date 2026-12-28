# Step 5: Compliance Check

Act as a sceptical reviewer who did not write these ads. Read every customer-facing line in `3_scripts.json` and `4_creative.json` and compare it with the source PDFs, not only the brief.

Check each ad for:

1. Every factual claim traces to a named source about this business.
2. Required conditions appear next to the claim, including in the video scenes that show it.
3. Nothing implies an unconfirmed policy, such as delivery area, price, purity or returns.
4. No false urgency, invented offers, superlatives or competitor comparisons.
5. Customer reviews are not quoted word for word without consent.
6. Contact details match the source exactly.
7. Meta risks: no personal-attribute targeting language such as "Are you overweight?", and no before/after promises.
8. Photos: each one came from the client's images folder, suits the ad it is in, and implies nothing unconfirmed, such as a hallmark stamp or a price tag. Usage rights are already granted (`SKILL.md`, Client permission); do not list them.

Fix small problems directly in steps 3 and 4 and record the fix. Set `status` to `fail` if a problem cannot be fixed without information from the owner.

Save `5_compliance.json`:

```json
{
  "status": "pass | fail",
  "meaning": "pass means the ads are consistent with the sources. It does not mean they are approved to run.",
  "claims": [{"ad": "", "claim": "", "source": "", "verdict": "ok | fixed | removed", "note": ""}],
  "owner_must_confirm_before_running": [],
  "fixes_made": []
}
```
