"""Claude access for the language/judgment parts of the agents.

Each agent makes one structured request: system prompt + data in, JSON (validated against a
schema) out. These are not open-ended tool loops: the steps are fixed, so a structured call is
cheaper, testable and auditable. Claude has no Meta credentials and no write tools.

`ClaudeLLM` uses the official Anthropic SDK (`pip install anthropic`); credentials come from the
environment (ANTHROPIC_API_KEY or an `ant auth login` profile), never from code.
`FakeLLM` returns canned answers so Demo Mode and tests run offline.
"""
from __future__ import annotations

import json
import re
from typing import Any, Callable, Protocol

DEFAULT_MODEL = "claude-opus-5-5"


class LLMError(RuntimeError):
    pass


class LLMRefusal(LLMError):
    pass


class LLM(Protocol):
    def generate_json(self, *, task: str, system: str, prompt: str, schema: dict,
                      effort: str = "medium") -> dict: ...


class ClaudeLLM:
    """Structured-output calls to Claude via the Anthropic SDK."""

    def __init__(self, model: str = DEFAULT_MODEL, client: Any = None, max_tokens: int = 16000):
        if client is None:
            import anthropic  # optional dependency; imported only when Claude is actually used
            client = anthropic.Anthropic()
        self.client = client
        self.model = model
        self.max_tokens = max_tokens

    def generate_json(self, *, task: str, system: str, prompt: str, schema: dict,
                      effort: str = "medium") -> dict:
        response = self.client.beta.messages.create(
            model=self.model,
            max_tokens=self.max_tokens,
            # Server-side fallback: if a safety classifier declines, the API re-runs the request on a
            # recommended fallback model instead of returning a refusal.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            system=system,
            messages=[{"role": "user", "content": prompt}],
            output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}},
        )
        if response.stop_reason == "refusal":
            raise LLMRefusal(f"{task}: request declined ({getattr(response, 'stop_details', None)})")
        if response.stop_reason == "max_tokens":
            raise LLMError(f"{task}: output truncated at max_tokens")
        text = next((b.text for b in response.content if b.type == "text"), None)
        if text is None:
            raise LLMError(f"{task}: no text block in response")
        return json.loads(text)


class FakeLLM:
    """Deterministic stand-in. `responders` maps task name -> function(prompt) -> dict."""

    def __init__(self, responders: dict[str, Callable[[str], dict]] | None = None):
        self.responders = responders or {}
        self.calls: list[dict] = []

    def generate_json(self, *, task: str, system: str, prompt: str, schema: dict,
                      effort: str = "medium") -> dict:
        self.calls.append({"task": task, "system": system, "prompt": prompt})
        if task not in self.responders:
            raise LLMError(f"FakeLLM has no responder for task '{task}'")
        return self.responders[task](prompt)


# --------------------------------------------------------------------------- shared guardrails

SHARED_RULES = """\
Hard rules:
- Use only facts marked OWNER_CONFIRMED. Items marked AI_DISCOVERY_SUGGESTION are angle ideas, never facts.
- Never promise or imply guaranteed results, growth multiples (e.g. "5X"), rankings or revenue.
- Never invent prices, discounts, ratings, review counts, customer counts, testimonials, awards,
  certifications, partnerships, stock levels or deadlines.
- Never mention or compare with competitors.
- Never refer to a person's health, finances, religion, caste or other personal attributes ("Are you diabetic?").
- Do not propose budgets, dates or numbers; the system supplies those.
- Write in the brand tone given. Keep Hindi/Hinglish natural and respectful."""


def numbers_in(text: str) -> set[str]:
    """Numbers as written (commas removed), for the narrative number check."""
    return {m.replace(",", "") for m in re.findall(r"\d[\d,]*(?:\.\d+)?", text)}


def check_narrative_numbers(narrative: str, allowed: set[str]) -> list[str]:
    """Return numbers in `narrative` that are not in `allowed` (the computed report values)."""
    allowed_norm = {a.replace(",", "") for a in allowed}
    return sorted(n for n in numbers_in(narrative) if n not in allowed_norm)


_PROMISE_PATTERNS = [r"\b\d+(\.\d+)?\s?x\b", r"\byou (can|will|should) expect\b", r"\bexpect\s+(more|higher|\d)",
                     r"\bguarantee", r"\bwill (definitely|surely)\b", r"\bpakka\b",
                     r"\b(will|going to)\s+(grow|double|increase|triple|bring|get)\b"]


def check_narrative_promises(narrative: str) -> list[str]:
    """Return forecast/multiplier phrases in a report narrative. Reports describe what happened, never promise."""
    found = []
    for p in _PROMISE_PATTERNS:
        m = re.search(p, narrative, re.IGNORECASE)
        if m:
            found.append(m.group(0))
    return found
