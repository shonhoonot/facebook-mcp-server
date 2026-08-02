"""Validated, secret-safe runtime configuration."""

from __future__ import annotations

import json
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


class ConfigurationError(ValueError):
    """Raised when the server cannot start safely."""


@dataclass(frozen=True, slots=True)
class PageConfig:
    page_id: str
    token_env: str
    display_name: str | None = None


@dataclass(frozen=True, slots=True)
class Settings:
    graph_api_version: str
    pages: dict[str, PageConfig]
    timeout_seconds: float
    max_retries: int
    approval_store_path: Path
    audit_log_path: Path

    @classmethod
    def from_environment(cls, environ: Mapping[str, str] | None = None) -> Settings:
        load_dotenv()
        env = os.environ if environ is None else environ
        graph_api_version = _required(env, "FACEBOOK_GRAPH_API_VERSION")
        if not re.fullmatch(r"v\d+\.\d+", graph_api_version):
            raise ConfigurationError("FACEBOOK_GRAPH_API_VERSION must look like vNN.N")

        raw_pages = _required(env, "FACEBOOK_PAGES_JSON")
        try:
            page_items = json.loads(raw_pages)
        except json.JSONDecodeError as error:
            raise ConfigurationError("FACEBOOK_PAGES_JSON must be valid JSON") from error
        if not isinstance(page_items, list) or not page_items:
            raise ConfigurationError("FACEBOOK_PAGES_JSON must contain at least one Page")

        pages: dict[str, PageConfig] = {}
        for item in page_items:
            if not isinstance(item, dict):
                raise ConfigurationError("Each FACEBOOK_PAGES_JSON item must be an object")
            page_id = item.get("page_id")
            token_env = item.get("token_env")
            display_name = item.get("display_name")
            if (
                not isinstance(page_id, str)
                or not page_id.strip()
                or not isinstance(token_env, str)
                or not token_env.strip()
            ):
                raise ConfigurationError("Every Page needs page_id and token_env")
            if page_id in pages:
                raise ConfigurationError("FACEBOOK_PAGES_JSON contains duplicate page_id values")
            _required(env, token_env)
            pages[page_id] = PageConfig(
                page_id=page_id,
                token_env=token_env,
                display_name=display_name if isinstance(display_name, str) else None,
            )

        timeout_seconds = _number(env, "FACEBOOK_TIMEOUT_SECONDS", default=10, minimum=1, maximum=60)
        max_retries = int(_number(env, "FACEBOOK_MAX_RETRIES", default=3, minimum=0, maximum=8))
        approval_store_path = Path(env.get("FACEBOOK_APPROVAL_STORE_PATH", ".facebook-mcp/approvals.json"))
        audit_log_path = Path(env.get("FACEBOOK_AUDIT_LOG_PATH", ".facebook-mcp/audit.jsonl"))
        return cls(
            graph_api_version=graph_api_version,
            pages=pages,
            timeout_seconds=timeout_seconds,
            max_retries=max_retries,
            approval_store_path=approval_store_path,
            audit_log_path=audit_log_path,
        )


def _required(env: Mapping[str, str], name: str) -> str:
    value = env.get(name, "").strip()
    if not value:
        raise ConfigurationError(f"{name} is required")
    return value


def _number(env: Mapping[str, str], name: str, *, default: float, minimum: float, maximum: float) -> float:
    raw = env.get(name, str(default))
    try:
        value = float(raw)
    except ValueError as error:
        raise ConfigurationError(f"{name} must be a number") from error
    if not minimum <= value <= maximum:
        raise ConfigurationError(f"{name} must be between {minimum} and {maximum}")
    return value
