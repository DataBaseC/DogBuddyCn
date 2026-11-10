# DogBuddyCn — cache diagnostics API (0.29.x)
# Copyright (C) DogBuddyCn contributors — AGPL-3.0
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException


def router(svc, auth_deps) -> APIRouter:
    r = APIRouter(tags=["cache"])

    def _store() -> Any:
        store = getattr(svc, "kernel", None)
        if store is None:
            raise HTTPException(status_code=503, detail="内核未启用")
        return store

    @r.get("/cache/diagnostics", dependencies=auth_deps)
    def list_diagnostics(window_id: str = "", limit: int = 50) -> dict:
        store = _store()
        return {"rows": store.list_cache_diags(limit=limit, window_id=window_id),
                "summary": store.cache_diag_summary(window_id=window_id)}

    @r.get("/cache/diagnostics/summary", dependencies=auth_deps)
    def summary(window_id: str = "") -> dict:
        return _store().cache_diag_summary(window_id=window_id)

    return r
