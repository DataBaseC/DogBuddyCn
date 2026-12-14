# DogBuddyCn — event hooks (v0.32.0)
# Copyright (C) 2026 DogBuddyCn contributors — AGPL-3.0
"""Configurable event hooks: webhook or shell command on selected bus events.

Mainstream harnesses expose hooks so operators can wire notifications/CI/policy
without patching the loop. Ours deliberately stays small and safe:

  * configured only by the owner in config.yaml (`hooks: [{name,event,type,...}]`);
  * matching: exact event type, `prefix.*`, or `*`;
  * actions run in background tasks with a bounded timeout; a failing hook is
    audited and never blocks the event bus or the task;
  * `command` receives the redacted JSON payload on stdin (and via env
    DOGBUDDY_HOOK_EVENT / DOGBUDDY_HOOK_PAYLOAD); the child env is sanitised
    (`_child_env`), so `DOGBUDDY_*` secrets are never inherited;
  * no hooks configured → zero overhead (manager doesn't even subscribe).
"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from .redact import redact_obj, redact_text, register_secrets
from .tools.shell_ops import _child_env, _kill_process_group, _spawn_kwargs

logger = logging.getLogger("dogbuddy.hooks")


def _matches(pattern: str, event_type: str) -> bool:
    pat = str(pattern or "").strip()
    if not pat:
        return False
    if pat == "*":
        return True
    if pat.endswith("*"):
        return event_type.startswith(pat[:-1])
    return pat == event_type


class HookManager:
    def __init__(self, bus: Any = None, hooks: list[Any] | None = None,
                 db: Any = None, *, config: Any = None):
        self.bus = bus
        self.db = db
        self.hooks = list(hooks or [])
        self._tasks: set[asyncio.Task] = set()
        self._subscribed = False
        self._max_tasks = 32
        if config is not None:
            try:
                register_secrets(config=config)
            except Exception:  # noqa: BLE001
                pass

    @property
    def enabled(self) -> bool:
        return bool([h for h in self.hooks if getattr(h, "enabled", True)])

    def matching(self, event_type: str) -> list[Any]:
        return [h for h in self.hooks
                if getattr(h, "enabled", True) and _matches(getattr(h, "event", ""), event_type)]

    # ------------------------------------------------------------- lifecycle
    def start(self) -> None:
        if self.bus is None or not self.enabled or self._subscribed:
            return
        self.bus.subscribe("*", self._on_event)
        self._subscribed = True
        logger.info("hooks active: %d hook(s)", len(self.hooks))

    async def close(self) -> None:
        if self._subscribed and self.bus is not None:
            try:
                self.bus.unsubscribe("*", self._on_event)
            except Exception:  # noqa: BLE001
                pass
        self._subscribed = False
        for t in list(self._tasks):
            t.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()

    async def _on_event(self, event: Any) -> None:
        await self.fire(event)

    async def fire(self, event: Any) -> int:
        """Schedule matching hooks for one event; returns how many were started."""
        etype = str(getattr(event, "type", "") or "")
        hooks = self.matching(etype)
        if not hooks:
            return 0
        payload = redact_obj(dict(getattr(event, "payload", None) or {}))
        for h in hooks:
            if len(self._tasks) >= self._max_tasks:
                logger.warning("hooks: task cap reached (%d); dropping %s", self._max_tasks, etype)
                break
            task = asyncio.get_event_loop().create_task(self._run(h, etype, payload))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)
        return len(hooks)

    async def drain(self, timeout: float = 10.0) -> None:
        """Wait for in-flight hooks (tests / graceful shutdown best effort)."""
        if not self._tasks:
            return
        await asyncio.wait(list(self._tasks), timeout=timeout)

    # --------------------------------------------------------------- execute
    async def _run(self, hook: Any, etype: str, payload: dict[str, Any]) -> None:
        name = str(getattr(hook, "name", "") or "") or f"{etype}-hook"
        htype = str(getattr(hook, "type", "") or "webhook").lower()
        timeout = max(0.5, min(float(getattr(hook, "timeout_s", 10.0) or 10.0), 120.0))
        ok = False
        detail = ""
        try:
            if htype == "webhook":
                ok, detail = await self._webhook(hook, etype, payload, timeout)
            elif htype == "command":
                ok, detail = await self._command(hook, etype, payload, timeout)
            else:
                detail = f"unknown hook type: {htype}"
        except Exception as e:  # noqa: BLE001 — a hook must never crash the app
            detail = f"{type(e).__name__}: {e}"
            logger.warning("hook %s (%s) failed: %s", name, etype, detail)
        try:
            if self.db is not None:
                self.db.audit("system", "hook:run",
                              f"{name} event={etype} type={htype} ok={ok} "
                              f"{redact_text(detail)[:300]}")
        except Exception:  # noqa: BLE001
            logger.debug("hook audit failed", exc_info=True)

    async def _webhook(self, hook: Any, etype: str, payload: dict[str, Any],
                       timeout: float) -> tuple[bool, str]:
        import httpx
        url = str(getattr(hook, "url", "") or "").strip()
        if not url:
            return False, "webhook needs url"
        if not url.lower().startswith(("http://", "https://")):
            return False, "webhook url must be http(s)"
        body = {"event": etype, "payload": payload,
                "source": "dogbuddy", "hook": str(getattr(hook, "name", "") or "")}
        try:
            async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as c:
                r = await c.post(url, json=body)
            return (200 <= r.status_code < 300), f"HTTP {r.status_code}"
        except Exception as e:  # noqa: BLE001
            return False, f"{type(e).__name__}: {e}"

    async def _command(self, hook: Any, etype: str, payload: dict[str, Any],
                       timeout: float) -> tuple[bool, str]:
        import os
        cmd = str(getattr(hook, "command", "") or "").strip()
        if not cmd:
            return False, "command hook needs command"
        cwd = str(getattr(hook, "cwd", "") or "").strip() or None
        if cwd and not os.path.isdir(cwd):
            return False, f"cwd not found: {cwd}"
        env = _child_env()
        env["DOGBUDDY_HOOK_EVENT"] = etype
        env["DOGBUDDY_HOOK_PAYLOAD"] = json.dumps(payload, ensure_ascii=False)[:20000]
        stdin_data = env["DOGBUDDY_HOOK_PAYLOAD"].encode("utf-8")
        # Use the shell entry point: on Windows `create_subprocess_exec(cmd.exe,
        # "/c", 'echo x >> "C:\\..."')` mangles quotes and fails with "filename
        # syntax is incorrect"; create_subprocess_shell lets Python quote for
        # cmd.exe/COMSPEC correctly (redirection/quotes work on both platforms).
        proc = await asyncio.create_subprocess_shell(
            cmd, cwd=cwd, stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
            env=env, **_spawn_kwargs())
        try:
            out, _ = await asyncio.wait_for(proc.communicate(stdin_data), timeout=timeout)
            code = int(proc.returncode or 0)
            return code == 0, f"exit={code} out={(out or b'')[:200]!r}"
        except asyncio.TimeoutError:
            _kill_process_group(proc)
            try:
                await asyncio.wait_for(proc.wait(), timeout=5)
            except Exception:  # noqa: BLE001
                pass
            return False, f"timeout after {timeout:.0f}s"

    def health(self) -> dict[str, Any]:
        return {"total": len(self.hooks), "enabled": len([h for h in self.hooks if getattr(h, "enabled", True)]),
                "subscribed": self._subscribed, "inflight": len(self._tasks),
                "events": sorted({str(getattr(h, "event", "")) for h in self.hooks if getattr(h, "event", "")})}
