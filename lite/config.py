"""Lite app configuration.

Secrets stay in the process environment, local .env files, or Streamlit
Secrets and are never printed. `lite/.env` wins over the legacy repository
`.env`; Streamlit Secrets override local .env files; real environment
variables override both.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Mapping

from dotenv import dotenv_values

LITE_DIR = Path(__file__).resolve().parent
ROOT_DIR = LITE_DIR.parent


def _env_map(extra: Mapping[str, str] | None = None) -> dict[str, str]:
    values: dict[str, str] = {}
    for path in (ROOT_DIR / ".env", LITE_DIR / ".env"):
        if path.exists():
            values.update({k: v for k, v in dotenv_values(path).items() if v is not None})
    values.update(_streamlit_secret_values())
    values.update(os.environ)
    if extra:
        values.update({k: v for k, v in extra.items() if v is not None})
    return values


def _streamlit_secret_values() -> dict[str, str]:
    """Read flat top-level keys from Streamlit Community Cloud Secrets.

    Local scripts (tests, smoke) run outside a Streamlit runtime, where
    ``st.secrets`` can raise because no secrets.toml exists. That is normal
    and must not make configuration fail.
    """

    try:
        import streamlit as st

        secrets = st.secrets
        try:
            items = secrets.items()
        except Exception:
            return {}
        return {
            str(key): str(value)
            for key, value in items
            if isinstance(value, (str, int, float, bool))
        }
    except Exception:
        return {}


def _number(values: Mapping[str, str], key: str, default: float, *, cast=float):
    raw = values.get(key)
    if raw in (None, ""):
        return default
    try:
        return cast(raw)
    except (TypeError, ValueError):
        return default


def _optional_number(
    values: Mapping[str, str],
    key: str,
    *,
    cast=float,
    default=None,
):
    """Read an optional numeric setting.

    Missing key returns ``default``. An explicitly blank/0/none/unlimited
    value means no limit (None), which lets users disable a setting while
    keeping a non-None default.
    """

    if key not in values:
        return default
    raw = str(values.get(key) or "").strip()
    if not raw or raw.casefold() in {"0", "none", "off", "unlimited", "inf"}:
        return None
    try:
        value = cast(raw)
    except (TypeError, ValueError):
        return None
    if value <= 0:
        return None
    return value


@dataclass
class LiteConfig:
    model_name: str = "deepseek-chat"
    model_base_url: str = "https://api.deepseek.com"
    model_api_key: str = field(default="", repr=False)
    amap_api_key: str = field(default="", repr=False)
    amap_mcp_url: str = "https://mcp.amap.com/mcp"
    tavily_api_key: str = field(default="", repr=False)
    tavily_base_url: str = "https://api.tavily.com"
    app_password: str = field(default="", repr=False)
    # Public deployments can force visitor-supplied keys even if a deployer
    # accidentally leaves owner keys in .env / Streamlit Secrets.
    byok_only: bool = False
    # User preference (2026-12-23): the agent should not be cut short by a
    # turn time/call cap. Per-request provider timeouts still protect against
    # a dead connection; all caps can be explicitly re-enabled by env.
    max_model_calls: int | None = None
    max_tool_calls: int | None = None
    max_external_calls: int | None = None
    max_seconds: float | None = None
    # Last-resort guard against an endless tool loop. This does not return a
    # timeout message: it removes tools and forces the model to answer with
    # what it has. 0 / blank / none disables the guard.
    finalize_after_model_calls: int | None = 80
    finalize_after_seconds: float | None = 900.0
    # Long multi-day plans can take longer than a single-line answer. This is
    # still only a per-request network timeout, not a turn-level cap.
    model_timeout_seconds: float = 120.0
    tool_timeout_seconds: float = 15.0
    amap_min_interval_seconds: float = 1.0
    max_search_results: int = 5
    max_place_results: int = 8
    max_page_chars: int = 6000

    @property
    def missing_required(self) -> list[str]:
        missing: list[str] = []
        if not self.model_api_key:
            missing.append("MODEL_API_KEY")
        if not self.amap_api_key:
            missing.append("AMAP_MAPS_API_KEY / AMAP_WEB_SERVICE_KEY")
        if not self.tavily_api_key:
            missing.append("TAVILY_API_KEY")
        return missing

    @property
    def configured(self) -> bool:
        return not self.missing_required


def load_config(env: Mapping[str, str] | None = None) -> LiteConfig:
    values = _env_map(env)
    return LiteConfig(
        model_name=str(values.get("MODEL_NAME") or values.get("MODEL_ID") or "deepseek-chat"),
        model_base_url=str(
            values.get("MODEL_BASE_URL") or "https://api.deepseek.com"
        ).rstrip("/"),
        model_api_key=str(values.get("MODEL_API_KEY") or ""),
        amap_api_key=str(
            values.get("AMAP_MAPS_API_KEY") or values.get("AMAP_WEB_SERVICE_KEY") or ""
        ),
        amap_mcp_url=str(
            values.get("AMAP_MCP_URL") or "https://mcp.amap.com/mcp"
        ),
        tavily_api_key=str(values.get("TAVILY_API_KEY") or ""),
        tavily_base_url=str(
            values.get("TAVILY_BASE_URL") or "https://api.tavily.com"
        ).rstrip("/"),
        app_password=str(values.get("APP_PASSWORD") or ""),
        byok_only=str(values.get("LITE_BYOK_ONLY") or "").strip().casefold()
        in {"1", "true", "yes", "on"},
        max_model_calls=_optional_number(
            values, "LITE_MAX_MODEL_CALLS", cast=int
        ),
        max_tool_calls=_optional_number(
            values, "LITE_MAX_TOOL_CALLS", cast=int
        ),
        max_external_calls=_optional_number(
            values, "LITE_MAX_EXTERNAL_CALLS", cast=int
        ),
        max_seconds=_optional_number(values, "LITE_MAX_SECONDS"),
        finalize_after_model_calls=_optional_number(
            values,
            "LITE_FINALIZE_AFTER_MODEL_CALLS",
            cast=int,
            default=80,
        ),
        finalize_after_seconds=_optional_number(
            values, "LITE_FINALIZE_AFTER_SECONDS", default=900.0
        ),
        model_timeout_seconds=_number(values, "LITE_MODEL_TIMEOUT_SECONDS", 120.0),
        tool_timeout_seconds=_number(values, "LITE_TOOL_TIMEOUT_SECONDS", 15.0),
        amap_min_interval_seconds=_number(
            values, "LITE_AMAP_MIN_INTERVAL_SECONDS", 1.0
        ),
        max_search_results=_number(values, "LITE_MAX_SEARCH_RESULTS", 5, cast=int),
        max_place_results=_number(values, "LITE_MAX_PLACE_RESULTS", 8, cast=int),
        max_page_chars=_number(values, "LITE_MAX_PAGE_CHARS", 6000, cast=int),
    )


def with_visitor_credentials(
    base_config: LiteConfig,
    *,
    model_name: str,
    model_base_url: str,
    model_api_key: str,
    amap_api_key: str,
    tavily_api_key: str,
) -> LiteConfig:
    """Create a per-session config using visitor-supplied credentials.

    Non-credential settings (timeouts, app password, BYOK flag) are inherited
    from the deployment configuration. All owner credential fields are
    replaced, so a visitor session cannot fall back to owner API keys.
    """

    return replace(
        base_config,
        model_name=model_name,
        model_base_url=model_base_url.rstrip("/"),
        model_api_key=model_api_key,
        amap_api_key=amap_api_key,
        tavily_api_key=tavily_api_key,
    )
