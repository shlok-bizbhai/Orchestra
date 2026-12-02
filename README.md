# Meta Ads orchestration: simulation-only demo

A Python reference implementation of a multi-agent Meta Ads workflow: readiness, strategy, creatives, compliance, human approvals, execution, analytics and optimisation. Code makes every decision about money and permissions. Claude, or scripted text standing in for it, only writes language.

> **Simulation only.** This repository has not been connected to or tested against a live Meta ad account. The demo never contacts Meta, publishes an ad or spends money. The sample business, Fernhollow Office Plants, is **fictional**, as are its contact details, services, prices, claims, assets and approvals.

Technical design: [docs/architecture.md](docs/architecture.md)

## Install

Python 3.11 or newer. The demo and tests use only the standard library, so there is nothing to install. Run all commands from the repository root.

Optional extras (the Anthropic SDK, and time zone data for Windows):

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -r requirements-optional.txt
```

## Run the demo

```bash
python -m bizbhai_orchestration.demo.run_demo
```

| Option | Meaning |
|---|---|
| `--config FILE.json` | Business configuration. Default: `bizbhai_orchestration/demo/fictional_business.json` |
| `--out DIR` | Output folder. Default: `demo_output/<config name>`, which Git ignores. Other folders may not be ignored |
| `--claude` | Use the real Claude API for text. Needs Anthropic credentials in the environment, is billed, and sends the configured profile to Anthropic. Meta stays simulated |

The demo:

1. Checks the unmodified profile in live mode. The result is `BLOCKED`, with every gap listed.
2. Applies a labelled simulation overlay: budget, dates, area, Meta IDs, images and owner confirmations.
3. Runs strategy, creatives and compliance. Unapproved claims, invented testimonials, unconfirmed prices and unlicensed images are blocked.
4. Shows the executor refusing the simulation plan on the real Meta transport, before any request.
5. Creates the campaign `PAUSED` in an in-memory fake Meta API and takes it through a simulated go-live.
6. Reports on synthetic performance data, makes a recommendation and applies it after a simulated approval.

It writes `readiness_live.json`, `plan.json`, `report.json`, `meta_requests.json`, `demo_summary.json` and `audit.jsonl`.

## Use your own configuration

Copy `fictional_business.json` and edit the copy. The main sections are:

| Section | Content |
|---|---|
| `profile` | Business facts, each with a provenance tag. Only `OWNER_CONFIRMED` items may be stated in an ad |
| `proposed_campaign` | A recommended goal, not an owner decision |
| `simulation_only` | Stand-in confirmations, assets, connection and brief |
| `canned_ai` | Scripted text for each AI task. Not needed with `--claude` |

The demo refuses a configuration that is not clearly simulation-only: a brief not marked as simulation, Meta IDs that do not start with `SIM` / `act_SIM`, asset paths that are not `simulation://`, or anything that looks like a credential.

**Keep real business configurations out of this repository.** `.gitignore` covers only the specific private filenames it lists, not new ones.

## Test

```bash
python -m unittest discover -s tests -t .
```

The tests run offline. They cover readiness, compliance, approvals, execution, tenant isolation, rate limits, analytics, the audit log, configuration safety and a privacy scan of the shareable files.

## Simulation-only safeguards

- The demo uses an in-memory Meta transport and disables `urllib` network access while it runs.
- The executor refuses simulation-only plans on any non-simulated transport.
- Readiness blocks demo data in live mode.
- Campaigns, ad sets and ads can only be created `PAUSED`. Go-live needs a separate, hash-bound approval with a spend cap.
- Approvals in the demo are made by `SIMULATED-…` actors. They are not evidence that any person approved anything.
- The demo pins its date to the compliance rule pack's verification date so results are reproducible. Outside the demo, a pack older than 30 days fails closed.

The Graph API client in `meta_client.py` can make real HTTPS requests if someone writes code that gives it real credentials. Nothing in this repository does that. Do not do so without the work listed under "Before any live use" in the architecture document.

## Layout

| Path | Purpose |
|---|---|
| `bizbhai_orchestration/meta_ads/` | Reusable engine |
| `bizbhai_orchestration/demo/` | Demo runner and fictional configuration |
| `tests/` | Test suite |
| `docs/architecture.md` | Technical architecture |
