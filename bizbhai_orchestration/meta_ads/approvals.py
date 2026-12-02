"""Approval gates (to be surfaced in whatever UI hosts this module).

Every approval is bound to the SHA-256 hash of exactly what was approved. If the subject changes,
the hash changes and the old approval no longer counts.

Kinds:
  COMPLIANCE_REVIEW  platform compliance reviewer signs off regulated / flagged plans (before the owner sees them)
  PLAN               owner approves strategy + creatives + budget + dates + geography      (Gate 1)
  GO_LIVE            owner approves switching the PAUSED deployment on, with a spend cap    (Gate 2)
  OPTIMIZATION       owner approves one specific change                                     (Gate 3)
  AUTONOMY           owner approves raising the autonomy level
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from .audit import AuditLog

KINDS = {"COMPLIANCE_REVIEW", "PLAN", "GO_LIVE", "OPTIMIZATION", "AUTONOMY"}
DEFAULT_EXPIRY = {"GO_LIVE": timedelta(days=7), "OPTIMIZATION": timedelta(days=3)}
APPROVER_ROLES = {"COMPLIANCE_REVIEW": {"compliance_reviewer"}}
DEFAULT_APPROVER_ROLES = {"owner", "manager"}


class ApprovalRequired(PermissionError):
    pass


@dataclass
class ApprovalRequest:
    id: str
    tenant_id: str
    kind: str
    subject_hash: str
    summary: str
    details: dict
    requested_at: datetime
    expires_at: datetime | None
    max_spend_minor: int | None = None
    status: str = "PENDING"              # PENDING | APPROVED | REJECTED | EXPIRED | SUPERSEDED
    decided_by: str = ""
    decided_role: str = ""
    decided_at: datetime | None = None
    note: str = ""
    history: list[dict] = field(default_factory=list)


class ApprovalStore:
    def __init__(self, audit: AuditLog, now=lambda: datetime.now(timezone.utc)):
        self.audit = audit
        self.now = now
        self.requests: dict[str, ApprovalRequest] = {}

    def request(self, tenant_id: str, kind: str, subject_hash: str, summary: str, details: dict | None = None,
                max_spend_minor: int | None = None) -> ApprovalRequest:
        if kind not in KINDS:
            raise ValueError(kind)
        # A new request for the same tenant+kind supersedes older pending ones.
        for r in self.requests.values():
            if r.tenant_id == tenant_id and r.kind == kind and r.status == "PENDING":
                r.status = "SUPERSEDED"
        now = self.now()
        exp = DEFAULT_EXPIRY.get(kind)
        req = ApprovalRequest(id="apr_" + uuid.uuid4().hex[:12], tenant_id=tenant_id, kind=kind,
                              subject_hash=subject_hash, summary=summary, details=details or {},
                              requested_at=now, expires_at=(now + exp) if exp else None,
                              max_spend_minor=max_spend_minor)
        self.requests[req.id] = req
        self.audit.record(tenant_id, "system", f"approval.requested.{kind}",
                          {"approval_id": req.id, "subject_hash": subject_hash, "summary": summary,
                           "max_spend_minor": max_spend_minor})
        return req

    def decide(self, approval_id: str, *, approver: str, role: str, approve: bool, note: str = "",
               max_spend_minor: int | None = None) -> ApprovalRequest:
        req = self.requests[approval_id]
        if req.status != "PENDING":
            raise ValueError(f"Approval {approval_id} is {req.status}")
        allowed = APPROVER_ROLES.get(req.kind, DEFAULT_APPROVER_ROLES)
        if role not in allowed:
            raise PermissionError(f"Role '{role}' cannot decide {req.kind}")
        if req.expires_at and self.now() > req.expires_at:
            req.status = "EXPIRED"
            raise ValueError("Approval request expired")
        if max_spend_minor is not None:
            req.max_spend_minor = max_spend_minor
        req.status = "APPROVED" if approve else "REJECTED"
        req.decided_by, req.decided_role, req.decided_at, req.note = approver, role, self.now(), note
        self.audit.record(req.tenant_id, f"{role}:{approver}", f"approval.{req.status.lower()}.{req.kind}",
                          {"approval_id": req.id, "subject_hash": req.subject_hash, "note": note,
                           "max_spend_minor": req.max_spend_minor})
        return req

    def require(self, tenant_id: str, kind: str, subject_hash: str) -> ApprovalRequest:
        """Return the approved request for exactly this subject, or raise ApprovalRequired."""
        now = self.now()
        for r in self.requests.values():
            if (r.tenant_id == tenant_id and r.kind == kind and r.subject_hash == subject_hash
                    and r.status == "APPROVED" and (r.expires_at is None or now <= r.expires_at)):
                return r
        raise ApprovalRequired(f"No valid {kind} approval for tenant {tenant_id} and subject {subject_hash[:12]}")

    def pending(self, tenant_id: str) -> list[ApprovalRequest]:
        return [r for r in self.requests.values() if r.tenant_id == tenant_id and r.status == "PENDING"]
