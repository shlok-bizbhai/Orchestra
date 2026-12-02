# Technical architecture

This document describes the code in `bizbhai_orchestration/meta_ads/`. It contains no customer data. The only business used in examples is the fictional one in `demo/fictional_business.json`.

**Status: simulation only.** The workflow has been exercised against an in-memory fake Meta API, never a live ad account.

## Principles

1. **Code decides, Claude writes.** Objectives, budgets, dates, targeting, metrics and permissions come from deterministic code. Claude supplies text as schema-constrained JSON. It has no Meta credentials or write tools.
2. **Every fact has a provenance.** Ads may state only `OWNER_CONFIRMED` claims, offers and prices.
3. **Approvals are bound to content.** Each approval covers the SHA-256 hash of what was approved. Any edit invalidates it.
4. **Fail closed.** Missing information, a stale rule pack or an unavailable AI review stops the plan or sends it to a person.
5. **Simulation cannot leak into live.** Readiness and the executor each check for simulation data independently.

## Data flow

```
profile + brief + connection
        |
   Readiness --(not READY)--> stop
        |
   Strategy -> Creative -> Compliance --(not passed)--> stop
        |
   approval: COMPLIANCE_REVIEW (if flagged) + PLAN
        |
   Execution: create everything PAUSED
        |
   approval: GO_LIVE with spend cap
        |
   Execution: activate ads -> ad sets -> campaign
        |
   Analytics -> Optimization -> approval: OPTIMIZATION -> apply
```

`orchestrator.py` implements this as 14 steps: `prepare_plan()` (1-8), `execute()` and `go_live()` (9), `monitor()` and `apply()` (10-14). Every step writes to the audit log.

## Components

| Module | Responsibility |
|---|---|
| `models.py` | Dataclasses, provenance, hashing. Money is always integer minor units |
| `profile_loader.py` | JSON to profile, connection and brief. Null fields stay missing |
| `readiness.py` | `READY`, `NEEDS_INFORMATION` or `BLOCKED`. `dry_run` turns simulatable blockers into labelled warnings; `live` does not |
| `strategy.py` | Objective table, budget split and KPIs in code; rationale and audience text from Claude |
| `creative.py` | Ad variants that list the claim and asset IDs they rely on |
| `compliance.py`, `policy_pack.py` | Versioned rules and claim registry. Claude can add findings but never clear one |
| `approvals.py` | Hash-bound requests, approver roles, expiry |
| `execution.py` | The only module that writes campaigns. No LLM involved |
| `meta_client.py` | Graph API client, per-tenant asset guard, error classes, retries, and `FakeMetaTransport` |
| `analytics.py` | Metrics labelled measured, estimated or derived; checks on the AI narrative |
| `optimization.py` | Rules that produce recommendations. Nothing is applied automatically |
| `audit.py` | Append-only, hash-chained log with secret redaction |
| `secrets.py` | Secret store interface, with in-memory and environment versions for development |
| `llm.py` | Claude client, offline fake, shared prompt rules |

## Provenance

| Value | Usable in an ad |
|---|---|
| `OWNER_CONFIRMED` | Yes |
| `SOURCE_DOCUMENT_DRAFT` | No, awaiting confirmation |
| `OWNER_APPROVAL_REQUIRED` | No, blocked until verified |
| `AI_DISCOVERY_SUGGESTION`, `DISCOVERY_FACT`, `AI_GENERATED` | Not as a fact |
| `SIMULATION_ONLY` | Never in live mode |
| `NOT_PROVIDED` | No value |

A field, claim, offer or price loaded **without** a provenance tag defaults to `OWNER_CONFIRMED`. Tag every value explicitly in a new configuration.

## Approval gates

| Kind | Approver role | Expiry | Covers |
|---|---|---|---|
| `COMPLIANCE_REVIEW` | `compliance_reviewer` | None | Regulated or flagged plans |
| `PLAN` | `owner`, `manager` | None | Strategy, approved creatives, budget, dates, area |
| `GO_LIVE` | `owner`, `manager` | 7 days | One deployment, with a spend cap at or above its lifetime budget |
| `OPTIMIZATION` | `owner`, `manager` | 3 days | One specific change |
| `AUTONOMY` | `owner`, `manager` | None | Reserved. No code path uses it yet |

`ApprovalStore` checks the role it is given. It does not authenticate people; the host application must.

## Compliance

Deterministic rules cover guarantees, growth multipliers, revenue promises, testimonials and ratings, certifications and partnerships, free offers, superlatives, urgency, health claims, personal attributes and prescription drugs. Separate checks cover unapproved claims, prices, percentages, third-party and competitor names, image rights, sensitive targeting and financial language, which triggers a Special Ad Category.

- If the pack is more than 30 days past `PACK_LAST_VERIFIED`, every plan fails. Re-verify the policies by hand before changing that date.
- If Claude's second opinion fails with an `LLMError`, the plan goes to human review.
- The rules are a pre-filter, not legal advice. They do not replace Meta's own ad review.

## Execution safety

- The executor checks approvals and refuses simulation-only plans before any request.
- It refuses to create a campaign, ad set or ad with any status except `PAUSED`.
- By default, campaign, ad set, creative and ad creates are preceded by a `validate_only` request. Image uploads are not.
- Each object has a name tag built from the plan hash, and a ledger records its ID. A rerun reuses existing objects. Creatives and images are recovered only from the ledger, not by tag.
- Budget changes cannot raise the approved total.
- `pause_all()` needs no approval because it only reduces spend.
- `AssetGuard` rejects requests for objects outside the tenant's allowlist.

## Objective mapping

| Goal | Destination | Objective | Optimization goal |
|---|---|---|---|
| `more_bookings`, `whatsapp_conversations` | WhatsApp | `OUTCOME_ENGAGEMENT` | `CONVERSATIONS` |
| `more_leads` | WhatsApp | `OUTCOME_LEADS` | `CONVERSATIONS` |
| `more_leads`, `more_bookings` | Lead form | `OUTCOME_LEADS` | `LEAD_GENERATION` |
| `website_visits`, `more_bookings` | Website | `OUTCOME_TRAFFIC` | `LANDING_PAGE_VIEWS` (`LINK_CLICKS` without a pixel) |
| `awareness` | None | `OUTCOME_AWARENESS` | `REACH` |

Lead-form plans can be prepared, but the executor rejects them when it builds the creative because form creation is not implemented.

## Errors and rate limits

The client sorts errors into token, permission, rate limit, transient, policy and invalid request. It retries only rate-limit and transient errors, using Meta's usage headers or jittered backoff. Waits longer than `max_inline_wait_s` are raised so a job queue can reschedule the work.

## Demo Mode

`demo/run_demo.py` loads a JSON configuration, refuses anything not clearly simulation-only, and replaces `urllib`'s `urlopen` for the whole run so that a Meta call would raise an error and be counted. With `--claude`, only the Anthropic SDK uses the network.

## Before any live use

Not done in this repository:

- Meta app review, business verification and tenant onboarding.
- A sandbox `validate_only` run. It must settle the payload details not yet verified: the lead-form destination type, the Click-to-WhatsApp `promoted_object`, ad set budget sharing, and the creative enhancement opt-outs (`CREATIVE_FEATURE_OPT_OUTS` is empty, so Meta could alter approved copy).
- A managed secret store, and database-backed ledger, approvals, audit log and job queue. Approvals and the ledger are currently in memory.
- Authentication of approvers.
- Fresh verification of the API version and policy pack, plus legal review for regulated categories.
- Written owner authorisation for the real budget, dates, area, claims and assets.
