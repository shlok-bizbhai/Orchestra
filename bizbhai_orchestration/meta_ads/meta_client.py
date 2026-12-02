"""Per-tenant Meta Graph API client (Marketing API v27.0).

- Token is read from the SecretStore on each call (never cached in objects that get logged).
- appsecret_proof (HMAC-SHA256 of token with app secret) is sent when the app secret is available;
  the Meta app should have "Require app secret" switched on.
- AssetGuard rejects any path whose root object is not this tenant's (allowlist from onboarding +
  objects this client created).
- Errors are classified (token / permission / rate limit / transient / policy / invalid) and only
  rate-limit and transient errors are retried, with BUC-header-aware waits and jittered backoff.
- Waits longer than max_inline_wait_s raise RateLimitedError so the job queue can requeue the job
  instead of blocking a worker.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import random
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable

from .audit import AuditLog, redact
from .secrets import SecretNotFound, SecretStore, meta_token_secret_name

GRAPH_BASE = "https://graph.facebook.com"
DEFAULT_API_VERSION = "v27.0"
NON_ASSET_PATHS = {"search"}            # targeting search (city keys) is not tied to an asset


# --------------------------------------------------------------------------- errors

class MetaAPIError(RuntimeError):
    def __init__(self, message: str, *, code: int | None = None, subcode: int | None = None,
                 http_status: int | None = None, fbtrace_id: str = "", user_msg: str = ""):
        super().__init__(message)
        self.code, self.subcode, self.http_status = code, subcode, http_status
        self.fbtrace_id, self.user_msg = fbtrace_id, user_msg


class TokenInvalidError(MetaAPIError):      # 190: expired / revoked -> reconnect
    pass


class MetaPermissionError(MetaAPIError):    # 10, 200-299: permission not granted
    pass


class RateLimitedError(MetaAPIError):       # 4, 17, 32, 613, 80000-80014
    def __init__(self, *a, wait_seconds: float | None = None, **k):
        super().__init__(*a, **k)
        self.wait_seconds = wait_seconds


class TransientError(MetaAPIError):         # 1, 2, is_transient, 5xx
    pass


class PolicyError(MetaAPIError):            # 368 etc: blocked for policy
    pass


class InvalidRequestError(MetaAPIError):    # 100 and the rest: fix the request
    pass


class AssetNotAllowed(PermissionError):
    pass


# --------------------------------------------------------------------------- transport

@dataclass
class HttpResponse:
    status: int
    headers: dict[str, str]
    body: Any


Transport = Callable[[str, str, dict, dict | None], HttpResponse]


def _encode(params: dict) -> dict:
    return {k: (json.dumps(v, separators=(",", ":")) if isinstance(v, (dict, list)) else str(v))
            for k, v in params.items() if v is not None}


def urllib_transport(method: str, url: str, query: dict, form: dict | None, timeout: float = 60.0) -> HttpResponse:
    full = url + ("?" + urllib.parse.urlencode(_encode(query)) if query else "")
    data = urllib.parse.urlencode(_encode(form)).encode() if form is not None else None
    req = urllib.request.Request(full, data=data, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return HttpResponse(resp.status, {k.lower(): v for k, v in resp.headers.items()},
                                json.loads(resp.read() or b"{}"))
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            body = json.loads(raw or b"{}")
        except json.JSONDecodeError:
            body = {"error": {"message": raw[:200].decode(errors="replace")}}
        return HttpResponse(e.code, {k.lower(): v for k, v in e.headers.items()}, body)
    except urllib.error.URLError as e:
        return HttpResponse(599, {}, {"error": {"message": f"network: {e.reason}", "is_transient": True}})


# --------------------------------------------------------------------------- guard + client

@dataclass
class AssetGuard:
    tenant_id: str
    allowed: set[str] = field(default_factory=set)

    def register(self, object_id: str) -> None:
        self.allowed.add(str(object_id))

    def check(self, path: str) -> None:
        root = path.strip("/").split("/")[0]
        if root in NON_ASSET_PATHS:
            return
        if root not in self.allowed:
            raise AssetNotAllowed(f"Tenant {self.tenant_id} may not access '{root}'")


class MetaGraphClient:
    def __init__(self, tenant_id: str, secrets: SecretStore, guard: AssetGuard, *,
                 api_version: str = DEFAULT_API_VERSION, transport: Transport = urllib_transport,
                 audit: AuditLog | None = None, app_secret_name: str = "meta/app_secret",
                 max_attempts: int = 5, max_inline_wait_s: float = 900, throttle_at_pct: int = 90,
                 sleep: Callable[[float], None] = time.sleep, rng: Callable[[], float] = random.random):
        if not re.fullmatch(r"v\d+\.\d+", api_version):
            raise ValueError("api_version like 'v27.0'")
        self.tenant_id, self.secrets, self.guard = tenant_id, secrets, guard
        self.api_version, self.transport, self.audit = api_version, transport, audit
        self.app_secret_name = app_secret_name
        self.max_attempts, self.max_inline_wait_s, self.throttle_at_pct = max_attempts, max_inline_wait_s, throttle_at_pct
        self.sleep, self.rng = sleep, rng
        self.last_usage: dict[str, Any] = {}

    # -- public
    def get(self, path: str, params: dict | None = None) -> Any:
        return self._request("GET", path, dict(params or {}), None)

    def post(self, path: str, data: dict | None = None) -> Any:
        return self._request("POST", path, {}, dict(data or {}))

    # -- internals
    def _auth_params(self) -> dict:
        try:
            token = self.secrets.get(meta_token_secret_name(self.tenant_id))
        except SecretNotFound:
            raise TokenInvalidError("No Meta token stored for tenant", code=190)
        params = {"access_token": token}
        try:
            app_secret = self.secrets.get(self.app_secret_name)
            params["appsecret_proof"] = hmac.new(app_secret.encode(), token.encode(), hashlib.sha256).hexdigest()
        except SecretNotFound:
            pass
        return params

    def _request(self, method: str, path: str, query: dict, form: dict | None) -> Any:
        self.guard.check(path)
        url = f"{GRAPH_BASE}/{self.api_version}/{path.strip('/')}"
        for attempt in range(1, self.max_attempts + 1):
            self._maybe_throttle()
            auth = self._auth_params()
            q, f = (dict(query, **auth), None) if form is None else (query, dict(form, **auth))
            resp = self.transport(method, url, q, f)
            self._record_usage(resp.headers)
            body = resp.body if resp.body is not None else {}
            ok = 200 <= resp.status < 300 and not (isinstance(body, dict) and "error" in body)
            if self.audit:
                self.audit.record(self.tenant_id, "executor", f"meta.{method.lower()}", {
                    "path": path, "attempt": attempt, "http_status": resp.status,
                    "request": redact(form if form is not None else query),
                    "response_id": body.get("id") if isinstance(body, dict) else None,
                    "error": body.get("error") if isinstance(body, dict) else None,
                })
            if ok:
                return body
            err = self._classify(resp.status, body)
            if isinstance(err, (RateLimitedError, TransientError)) and attempt < self.max_attempts:
                wait = getattr(err, "wait_seconds", None) or self._backoff(attempt)
                if wait > self.max_inline_wait_s:
                    raise err
                self.sleep(wait)
                continue
            raise err
        raise TransientError("exhausted retries")  # pragma: no cover

    def _backoff(self, attempt: int) -> float:
        return min(300.0, 2.0 ** attempt) * (0.5 + self.rng() / 2)

    def _record_usage(self, headers: dict[str, str]) -> None:
        raw = headers.get("x-business-use-case-usage")
        if not raw:
            return
        try:
            self.last_usage = json.loads(raw)
        except json.JSONDecodeError:
            self.last_usage = {}

    def _usage_pct(self) -> tuple[int, float]:
        """(highest usage percent, estimated minutes to regain access) across BUC entries."""
        pct, regain = 0, 0.0
        for entries in self.last_usage.values():
            for e in entries if isinstance(entries, list) else []:
                pct = max(pct, int(e.get("call_count", 0)), int(e.get("total_cputime", 0)), int(e.get("total_time", 0)))
                regain = max(regain, float(e.get("estimated_time_to_regain_access", 0) or 0))
        return pct, regain

    def _maybe_throttle(self) -> None:
        pct, regain = self._usage_pct()
        if pct >= self.throttle_at_pct:
            self.sleep(max(5.0, regain * 60))

    def _classify(self, status: int, body: Any) -> MetaAPIError:
        e = body.get("error", {}) if isinstance(body, dict) else {}
        code, sub = e.get("code"), e.get("error_subcode")
        kw = dict(code=code, subcode=sub, http_status=status, fbtrace_id=e.get("fbtrace_id", ""),
                  user_msg=e.get("error_user_msg", ""))
        msg = e.get("message", f"HTTP {status}")
        if code == 190:
            return TokenInvalidError(msg, **kw)
        if code in (4, 17, 32, 613) or (isinstance(code, int) and 80000 <= code <= 80014):
            _, regain = self._usage_pct()
            return RateLimitedError(msg, wait_seconds=(regain * 60) or None, **kw)
        if code == 10 or (isinstance(code, int) and 200 <= code <= 299):
            return MetaPermissionError(msg, **kw)
        if code == 368:
            return PolicyError(msg, **kw)
        if code in (1, 2) or e.get("is_transient") or status >= 500:
            return TransientError(msg, **kw)
        return InvalidRequestError(msg, **kw)


# --------------------------------------------------------------------------- fake Meta (Demo Mode + tests)

class FakeMetaTransport:
    """In-memory stand-in for the Graph API. Records every request; never touches the network."""

    simulated = True                              # ExecutionAgent only runs simulation-only plans on this

    def __init__(self):
        self.requests: list[dict] = []
        self.objects: dict[str, dict] = {}
        self.review: dict[str, str] = {}          # ad id -> effective_status to report
        self.insights: dict[str, list[dict]] = {} # object id -> rows
        self.fail_queue: list[HttpResponse] = []
        self._n = 0

    def _id(self) -> str:
        self._n += 1
        return f"1202{self._n:011d}"

    def __call__(self, method: str, url: str, query: dict, form: dict | None) -> HttpResponse:
        path = url.split("/", 4)[4] if url.count("/") >= 4 else url
        params = dict(form or query)
        self.requests.append({"method": method, "path": path, "params": {k: v for k, v in params.items()
                                                                         if k not in ("access_token", "appsecret_proof")}})
        if self.fail_queue:
            return self.fail_queue.pop(0)
        parts = path.split("/")
        if method == "POST":
            if "validate_only" in json.dumps(params.get("execution_options", "")):
                return HttpResponse(200, {}, {"success": True})
            if len(parts) == 2 and parts[1] == "adimages":
                return HttpResponse(200, {}, {"images": {"bytes": {"hash": "imghash_" + self._id()[-4:]}}})
            if len(parts) == 2 and parts[1] in ("campaigns", "adsets", "adcreatives", "ads"):
                oid = self._id()
                self.objects[oid] = {"id": oid, "edge": parts[1], **params}
                return HttpResponse(200, {}, {"id": oid})
            if len(parts) == 1 and parts[0] in self.objects:
                self.objects[parts[0]].update(params)
                return HttpResponse(200, {}, {"success": True})
            return HttpResponse(400, {}, {"error": {"code": 100, "message": f"Unsupported POST {path}"}})
        # GET
        if parts[0] == "search":
            q = query.get("q", "")
            return HttpResponse(200, {}, {"data": [{"key": "fake_city_" + q.lower(), "name": q, "type": "city"}]})
        if len(parts) == 2 and parts[1] in ("campaigns", "adsets", "ads"):
            flt = query.get("filtering")
            needle = json.loads(flt)[0]["value"] if isinstance(flt, str) else (flt[0]["value"] if flt else "")
            data = [{"id": o["id"], "name": o.get("name", "")} for o in self.objects.values()
                    if o["edge"] == parts[1] and needle in o.get("name", "")]
            return HttpResponse(200, {}, {"data": data})
        if len(parts) == 2 and parts[1] == "insights":
            level = query.get("level", "")
            return HttpResponse(200, {}, {"data": self.insights.get(f"{parts[0]}:{level}", self.insights.get(parts[0], []))})
        if len(parts) == 1 and parts[0] in self.objects:
            o = self.objects[parts[0]]
            eff = self.review.get(o["id"], o.get("status", "PAUSED"))
            return HttpResponse(200, {}, {"id": o["id"], "status": o.get("status"), "effective_status": eff,
                                          "ad_review_feedback": {} if eff != "DISAPPROVED" else
                                          {"global": {"policy": "Ad rejected in simulation"}}})
        return HttpResponse(404, {}, {"error": {"code": 100, "message": f"Unknown object {path}"}})
