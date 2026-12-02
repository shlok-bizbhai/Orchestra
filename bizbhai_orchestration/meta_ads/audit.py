"""Append-only, hash-chained audit log (JSONL). verify() detects edits or deletions."""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .models import canonical_json, to_jsonable

_SECRET_KEYS = re.compile(r"(access_token|appsecret_proof|token|secret|authorization|password)", re.IGNORECASE)
GENESIS = "0" * 64


def redact(obj: Any) -> Any:
    obj = to_jsonable(obj)
    if isinstance(obj, dict):
        return {k: ("[REDACTED]" if _SECRET_KEYS.search(k) else redact(v)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [redact(v) for v in obj]
    if isinstance(obj, str):
        return re.sub(r"(access_token=)[^&\s]+", r"\1[REDACTED]", obj)
    return obj


class AuditLog:
    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path else None
        self.entries: list[dict] = []
        if self.path and self.path.exists():
            self.entries = [json.loads(line) for line in self.path.read_text(encoding="utf-8").splitlines() if line]

    def record(self, tenant_id: str, actor: str, action: str, details: dict | None = None) -> dict:
        prev = self.entries[-1]["entry_hash"] if self.entries else GENESIS
        body = {
            "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "tenant_id": tenant_id, "actor": actor, "action": action,
            "details": redact(details or {}), "prev_hash": prev,
        }
        body["entry_hash"] = hashlib.sha256((prev + canonical_json(body)).encode("utf-8")).hexdigest()
        self.entries.append(body)
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(body, ensure_ascii=False) + "\n")
        return body

    def verify(self) -> bool:
        prev = GENESIS
        for e in self.entries:
            body = {k: v for k, v in e.items() if k != "entry_hash"}
            if body.get("prev_hash") != prev:
                return False
            if hashlib.sha256((prev + canonical_json(body)).encode("utf-8")).hexdigest() != e["entry_hash"]:
                return False
            prev = e["entry_hash"]
        return True

    def for_tenant(self, tenant_id: str) -> list[dict]:
        return [e for e in self.entries if e["tenant_id"] == tenant_id]
