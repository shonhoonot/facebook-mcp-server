"""Token resolution boundary. Implement this protocol for Supabase, KMS, or Vault later."""

from __future__ import annotations

import os
from typing import Protocol

from .config import PageConfig


class TokenProvider(Protocol):
    def get_page_token(self, page: PageConfig) -> str: ...


class EnvironmentTokenProvider:
    """Reads tokens only at request time; tokens are never serialized or logged."""

    def get_page_token(self, page: PageConfig) -> str:
        token = os.environ.get(page.token_env, "").strip()
        if not token:
            raise TokenProviderError("A configured Page token is unavailable")
        return token


class TokenProviderError(RuntimeError):
    pass
