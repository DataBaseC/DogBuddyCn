# DogBuddyCn — secret redaction (v0.32.0)
# Copyright (C) 2026 DogBuddyCn contributors — AGPL-3.0
"""Keep credentials out of conversation history, audit trails and logs.

Why this exists (2026-12-14 incident): the admin agent ran `server_exec cat
/etc/dogbuddy/config.yaml` and injected that output into a worker's context.
Messages then stored the full config — LLM API key, web auth token and web
password — and `/api/admin/chat/messages` returned it verbatim to anyone with a
web token. Masking `/api/settings` was useless while history kept the raw text.

Defence in depth:
  * `collect_secrets(config)` gathers every configured secret value;
  * `register_secrets()` installs them (called on startup and after every save);
  * `redact_text` / `redact_obj` replace both known secret values and generic
    credential shapes (`api_key: ...`, `?token=...`, `Authorization: Bearer ...`);
  * DB writes (messages / audit / runs / job runs / kernel JSON) and log
    handlers apply redaction at the boundary;
  * `scripts/scrub_secrets.py` cleans data written before this module existed.
"""
from __future__ import annotations

import logging
import os
import re
from typing import Any, Iterable

REDACTED = "[REDACTED]"

#: Config keys whose values are secrets. `env` maps are treated as all-secret.
_SECRET_KEY_NAMES = {
    "api_key", "apikey", "auth_token", "access_token", "agent_token",
    "web_token", "password", "passwd", "secret", "client_secret",
    "token", "keys", "private_key", "api_token",
}
_ENV_SECRET_MARKERS = ("KEY", "TOKEN", "SECRET", "PASSWORD", "PASSWD")

_secret_values: set[str] = set()

# Generic credential shapes. Keep them narrow enough to leave ordinary prose
# alone, but broad enough to catch YAML / JSON / env / URL spellings.
_KV_RE = re.compile(
    r"""(?i)((?:api[_-]?key|auth[_-]?token|access[_-]?token|agent[_-]?token|"""
    r"""web[_-]?token|password|passwd|secret|token)\s*["']?\s*[:=]\s*["']?)"""
    r"""([^\s"',;&]{6,})""")
_QUERY_RE = re.compile(
    r"""(?i)([?&](?:token|api_key|access_token|agent_token|password|secret)=)"""
    r"""([^&\s"']+)""")
_BEARER_RE = re.compile(r"""(?i)(Authorization\s*:\s*Bearer\s+)(\S+)""")
_HEADER_RE = re.compile(r"""(?i)(X-(?:Auth|Agent)-Token\s*:\s*)(\S+)""")
_SK_RE = re.compile(r"""\bsk-[A-Za-z0-9_\-]{16,}\b""")
_ALREADY_RE = re.compile(r"""^\[REDACTED\]|\*{6,}""")
_PLACEHOLDER_RE = re.compile(r"""^[$<{(]|^\[?[A-Z_]{3,}\]?$""")

_PATTERNS = (
    (_KV_RE, r"\1" + REDACTED),
    (_QUERY_RE, r"\1" + REDACTED),
    (_BEARER_RE, r"\1" + REDACTED),
    (_HEADER_RE, r"\1" + REDACTED),
)


# --------------------------------------------------------------------- collect
def _walk(value: Any, out: set[str], *, all_values: bool = False,
          parent_key: str = "") -> None:
    if value is None:
        return
    if isinstance(value, str):
        if all_values and len(value.strip()) >= 4:
            out.add(value.strip())
        return
    if isinstance(value, (bytes, bytearray)):
        try:
            _walk(value.decode("utf-8", "replace"), out, all_values=all_values,
                  parent_key=parent_key)
        except Exception:  # noqa: BLE001
            pass
        return
    if isinstance(value, (list, tuple, set)):
        for item in value:
            _walk(item, out, all_values=all_values, parent_key=parent_key)
        return
    if isinstance(value, dict):
        for k, v in value.items():
            key = str(k)
            low = key.lower()
            is_secret = low in _SECRET_KEY_NAMES
            # MCP server `env` maps and generic `headers` maps are all-secret.
            if low in ("env", "headers", "secrets") and isinstance(v, dict):
                for ev in v.values():
                    _walk(ev, out, all_values=True, parent_key=key)
                continue
            # `llm.keys` is a list of API keys.
            if is_secret or low.endswith(("_api_key", "_token", "_password", "_secret")):
                _walk(v, out, all_values=True, parent_key=key)
            else:
                _walk(v, out, all_values=False, parent_key=key)
        return
    # Pydantic models / dataclasses
    dump = getattr(value, "model_dump", None)
    if callable(dump):
        try:
            _walk(dump(), out, all_values=all_values, parent_key=parent_key)
            return
        except Exception:  # noqa: BLE001
            pass
    if hasattr(value, "__dict__"):
        _walk(vars(value), out, all_values=all_values, parent_key=parent_key)


def collect_secrets(obj: Any = None, *, include_env: bool = True) -> set[str]:
    """Extract every secret-like value from config/dict/model + process env."""
    out: set[str] = set()
    if obj is not None:
        _walk(obj, out)
    if include_env:
        for k, v in os.environ.items():
            if k.startswith("DOGBUDDY_") and any(
                    m in k.upper() for m in _ENV_SECRET_MARKERS):
                if len(v.strip()) >= 4:
                    out.add(v.strip())
    # Never redact tiny values (e.g. tokens "1", booleans) — too many false hits.
    return {s for s in out if len(s) >= 4}


def register_secrets(secrets: Iterable[str] | None = None, *,
                     config: Any = None, include_env: bool = True) -> set[str]:
    """Add known secrets to the process-wide redaction set. Returns the set."""
    found = set(secrets or ())
    if config is not None:
        found |= collect_secrets(config, include_env=include_env)
    if include_env and not found:
        found |= collect_secrets(None, include_env=True)
    for s in found:
        if isinstance(s, str) and len(s.strip()) >= 4:
            _secret_values.add(s.strip())
    return set(_secret_values)


def clear_secrets() -> None:
    """Test helper: drop registered secrets."""
    _secret_values.clear()


# ---------------------------------------------------------------------- redact
def redact_text(text: Any) -> str:
    """Redact known secret values and generic credential patterns in *text*."""
    if text is None:
        return ""
    s = text if isinstance(text, str) else str(text)
    if not s:
        return s
    for val in sorted(_secret_values, key=len, reverse=True):
        if val and val in s:
            s = s.replace(val, REDACTED)
    for pat, repl in _PATTERNS:
        # Skip values that are already redacted / masked / template placeholders
        # (`Bearer $POST_TOKEN`, `token=<TOKEN>`, `token={{X}}`) — redacting a
        # variable name destroys the command without protecting any secret.
        def _repl(m: re.Match) -> str:
            val = m.group(2) or ""
            if _ALREADY_RE.match(val) or _PLACEHOLDER_RE.match(val):
                return m.group(0)
            return m.group(1) + REDACTED
        s = pat.sub(_repl, s)
    s = _SK_RE.sub(REDACTED, s)
    return s


def redact_obj(value: Any) -> Any:
    """Recursively redact strings inside dicts/lists; scalars pass through."""
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, dict):
        return {k: redact_obj(v) for k, v in value.items()}
    if isinstance(value, list):
        return [redact_obj(v) for v in value]
    if isinstance(value, tuple):
        return tuple(redact_obj(v) for v in value)
    return value


# ------------------------------------------------------------------- logging
class SecretRedactingFilter(logging.Filter):
    """Logging filter that applies the same redaction to every record."""

    def filter(self, record: logging.LogRecord) -> bool:  # noqa: A003
        try:
            msg = record.getMessage()
            red = redact_text(msg)
            if red != msg:
                record.msg = red
                record.args = ()
        except Exception:  # noqa: BLE001 — logging must never break
            pass
        return True


def install_log_redaction(loggers: Iterable[str] = ("", "dogbuddy",
                                                    "uvicorn", "uvicorn.access",
                                                    "uvicorn.error"),
                          *, filter_obj: logging.Filter | None = None) -> None:
    """Attach a redacting filter to handlers/loggers (idempotent)."""
    f = filter_obj or SecretRedactingFilter()
    for name in loggers:
        lg = logging.getLogger(name)
        if not any(isinstance(x, SecretRedactingFilter) for x in lg.filters):
            lg.addFilter(f)
        for h in lg.handlers:
            if not any(isinstance(x, SecretRedactingFilter) for x in h.filters):
                h.addFilter(f)


__all__ = [
    "REDACTED", "collect_secrets", "register_secrets", "clear_secrets",
    "redact_text", "redact_obj", "SecretRedactingFilter", "install_log_redaction",
]
