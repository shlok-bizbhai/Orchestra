"""Secret access. Tokens never live in code, config files or the database.

Production: implement SecretStore against GCP Secret Manager / AWS Secrets Manager / Vault (KMS-encrypted),
with one secret per tenant at  meta/<tenant_id>/bisu_token  and the app secret at  meta/app_secret.
EnvSecretStore is for local development only.
"""
from __future__ import annotations

import os
import re
from typing import Protocol


class SecretNotFound(KeyError):
    pass


class SecretStore(Protocol):
    def get(self, name: str) -> str: ...


def meta_token_secret_name(tenant_id: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", tenant_id):
        raise ValueError("invalid tenant id")
    return f"meta/{tenant_id}/bisu_token"


class EnvSecretStore:
    """meta/<tenant>/bisu_token -> env META_ADS_SECRET__META__<TENANT>__BISU_TOKEN (dev only)."""

    def get(self, name: str) -> str:
        env = "META_ADS_SECRET__" + re.sub(r"[^A-Za-z0-9]", "_", name.replace("/", "__")).upper()
        val = os.environ.get(env)
        if not val:
            raise SecretNotFound(name)
        return val


class InMemorySecretStore:
    """For tests and Demo Mode."""

    def __init__(self, values: dict[str, str] | None = None):
        self._values = dict(values or {})

    def put(self, name: str, value: str) -> None:
        self._values[name] = value

    def get(self, name: str) -> str:
        if name not in self._values:
            raise SecretNotFound(name)
        return self._values[name]
