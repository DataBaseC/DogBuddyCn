# DogBuddyCn — AI review shadow service (0.24.0)
# Copyright (C) DogBuddyCn contributors — AGPL-3.0
"""Run.finished → ReviewRequest → optional reviewer run.

Shadow mode never blocks delivery: the WorkItem keeps its status and only
`review_status` changes. Missing reviewer / parse errors become
`waiting_human` / `error`, never an implicit PASS.
"""
from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from typing import Any

from ..events.bus import Event

logger = logging.getLogger("dogbuddy.services.review")


def parse_verdict(text: str) -> dict[str, Any] | None:
    """Extract the first valid JSON object with verdict PASS/FAIL."""
    raw = str(text or "")
    dec = json.JSONDecoder()
    for i, ch in enumerate(raw):
        if ch != "{":
            continue
        try:
            obj, _ = dec.raw_decode(raw[i:])
        except (ValueError, json.JSONDecodeError):
            continue
        if not isinstance(obj, dict):
            continue
        verdict = str(obj.get("verdict") or "").upper()
        if verdict not in ("PASS", "FAIL"):
            continue
        findings = obj.get("findings") if isinstance(obj.get("findings"), list) else []
        if verdict == "FAIL" and not findings:
            # FAIL without evidence is not actionable; treat as malformed.
            continue
        if verdict == "PASS" and any(
                str(f.get("severity") or "").lower() == "blocking"
                for f in findings if isinstance(f, dict)):
            continue
        obj["verdict"] = verdict
        obj["findings"] = findings
        return obj
    return None


class ReviewService:
    def __init__(self, store: Any, windows: Any, bus: Any,
                 mode: str = "off", window_id: str = "",
                 db: Any = None, max_rework: int = 1,
                 timeout_s: float = 1800.0):
        self.store = store
        self.windows = windows
        self.bus = bus
        self.db = db
        self.max_rework = max(0, int(max_rework))
        self.mode = str(mode or "off").lower()
        self.window_id = str(window_id or "")
        self.timeout_s = max(0.0, float(timeout_s or 0))
        self._subscribed = False
        self._timeouts: dict[str, asyncio.Task] = {}

    @property
    def enabled(self) -> bool:
        return self.mode in ("shadow", "enforce") and self.store is not None

    def start(self) -> None:
        # Always subscribe: even when review.mode=off we still need to close
        # WorkItem lifecycle (otherwise Router-created items stay `working` forever).
        if self.enabled:
            self._recover_orphans()
        if self.bus is not None and not self._subscribed:
            self.bus.subscribe("run.finished", self.on_run_finished)
            self._subscribed = True

    def _recover_orphans(self) -> None:
        """重启后 queued/running 的 review 不可能再收到事件，转人工。"""
        try:
            rows = (self.store.list_review_requests(limit=1000, status="queued")
                    + self.store.list_review_requests(limit=1000, status="running"))
        except Exception:  # noqa: BLE001
            logger.warning("review recovery scan failed", exc_info=True)
            return
        for req in rows:
            try:
                self._waiting(str(req.get("id") or ""),
                              "review interrupted by restart")
            except Exception:  # noqa: BLE001
                logger.debug("review recovery item failed", exc_info=True)

    async def on_run_finished(self, event: Event) -> None:
        p = dict(event.payload or {})
        if str(p.get("kind") or "") == "review":
            if self.enabled:
                self._finish_review(p)
            return
        handled = self._maybe_request(p) if self.enabled else False
        if not handled:
            # 没有进入 review（mode off / 无需审核 / 非 WorkItem 运行）→ 同步收口。
            self._sync_work_item(p)

    def _sync_work_item(self, p: dict[str, Any]) -> None:
        """Close WorkItems that don't enter the review pipeline.

        v0.32.0：此前只有 review PASS/FAIL/override 会改 WorkItem.status，于是
        shadow/off/无需审核的任务永远停在 working，`/continue` 还能把已完成
        任务当 open 续跑。这里按运行终态收口。
        """
        wid = str(p.get("work_item_id") or "")
        if not wid or str(p.get("parent_run_id") or ""):
            return
        if str(p.get("kind") or "") == "group_step":
            return
        try:
            wi = self.store.get_work_item(wid)
            if not wi:
                return
            if str(wi.get("status") or "") not in ("open", "working"):
                return
            status = str(p.get("status") or "")
            fields: dict[str, Any] = {}
            if status in ("done",):
                fields["status"] = "done"
            elif status in ("failed", "timeout", "error", "cancelled", "interrupted"):
                fields["status"] = "failed"
            elif status == "partial":
                # 撞上限/部分完成：如实标 waiting_human，避免假装 done。
                fields["status"] = "waiting_human"
            if fields:
                self.store.update_work_item(wid, **fields)
                self._audit(f"work item synced: {wid} -> {fields['status']} (run {status})")
                self._emit("work_item.updated", {"work_item_id": wid, **fields,
                                                 "run_id": p.get("id", "")})
        except Exception:  # noqa: BLE001 — lifecycle sync must never break event dispatch
            logger.debug("work item sync failed", exc_info=True)

    def _maybe_request(self, p: dict[str, Any]) -> bool:
        status = str(p.get("status") or "")
        wid = str(p.get("work_item_id") or "")
        if status not in ("done", "partial") or not wid:
            return False
        if str(p.get("parent_run_id") or ""):
            return False
        if str(p.get("kind") or "") in ("review", "group_step"):
            return False
        wi = self.store.get_work_item(wid)
        if not wi or not int(wi.get("review_required") or 0):
            return False
        run_id = str(p.get("id") or "")
        req, created = self.store.create_review_request(
            work_item_id=wid, run_id=run_id,
            reviewer_window_id=self.window_id)
        if not created:
            return True          # already queued/decided for this run
        self.store.update_work_item(wid, review_status="queued")
        self._audit(f"review requested: {req['id']} run={run_id} wi={wid}")
        self._emit("review.requested", {"review_id": req["id"], "work_item_id": wid,
                                        "run_id": run_id})
        if not self.window_id:
            self._waiting(req["id"], "no reviewer window configured")
            return True
        reviewer = self.windows.get(self.window_id) if self.windows else None
        if reviewer is None:
            self._waiting(req["id"], f"reviewer window missing: {self.window_id}")
            return True
        # 审查必须由硬只读的 worker_reviewer 执行，且不是执行者自己；工作区
        # 必须相同，否则它根本看不到改动（旧实现只检查窗口存在）。
        role = str(getattr(reviewer, "role", "") or "")
        worker_wid = str(wi.get("window_id") or "")
        if role != "worker_reviewer":
            self._waiting(req["id"], f"reviewer window role={role or '?'} (need worker_reviewer)")
            return True
        if worker_wid and str(reviewer.id) == worker_wid:
            self._waiting(req["id"], "reviewer window is the worker itself (self-review)")
            return True
        try:
            rws = str(Path(self.windows.effective_workspace(reviewer)).resolve())
            wws = (""
                   if not worker_wid or self.windows.get(worker_wid) is None
                   else str(Path(self.windows.effective_workspace(self.windows.get(worker_wid))).resolve()))
            if wws and rws != wws:
                self._waiting(req["id"],
                              f"reviewer workspace differs (reviewer={rws} worker={wws})")
                return True
        except Exception:  # noqa: BLE001 — path check failure falls through to run (safer than silently skipping?)
            logger.debug("review workspace check failed", exc_info=True)
        prompt = self._review_prompt(wi, p)
        try:
            handle = self.windows.dispatch_run(
                window_id=reviewer.id, prompt=prompt, origin="review",
                kind="prompt", urgent=True, sender="reviewer",
                work_item_id=wid, extra_meta={"review_id": req["id"]})
        except Exception as e:  # noqa: BLE001 — review failure cannot block delivery
            logger.warning("review dispatch failed", exc_info=True)
            self.store.update_review_request(
                req["id"], status="error", summary=f"dispatch failed: {e}")
            fields = {"review_status": "error"}
            if self.mode == "enforce":
                fields["status"] = "waiting_human"
            self.store.update_work_item(wid, **fields)
            self._emit("review.waiting_human", {"review_id": req["id"],
                                                "work_item_id": wid,
                                                "reason": f"dispatch failed: {e}"})
            return True
        self.store.update_review_request(
            req["id"], status="running", reviewer_run_id=handle.run_id)
        self.store.update_work_item(wid, review_status="running")
        self._arm_timeout(req["id"], handle.run_id)
        self._audit(f"review running: {req['id']} reviewer_run={handle.run_id}")
        return True

    def _arm_timeout(self, review_id: str, reviewer_run_id: str) -> None:
        if self.timeout_s <= 0:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        self._cancel_timeout(review_id)
        self._timeouts[review_id] = loop.create_task(
            self._watch_timeout(review_id, reviewer_run_id))

    def _cancel_timeout(self, review_id: str) -> None:
        task = self._timeouts.pop(review_id, None)
        if task is not None and not task.done():
            task.cancel()

    async def _watch_timeout(self, review_id: str, reviewer_run_id: str) -> None:
        try:
            await asyncio.sleep(self.timeout_s)
        except asyncio.CancelledError:
            return
        req = self.store.get_review_request(review_id)
        if req is None or str(req.get("status") or "") not in ("queued", "running"):
            return
        if reviewer_run_id and self.windows is not None:
            try:
                self.windows.cancel_run(reviewer_run_id)
            except Exception:  # noqa: BLE001
                logger.warning("review timeout cancel failed", exc_info=True)
        self._waiting(review_id,
                      f"review timeout after {self.timeout_s:.0f}s")
        self._audit(f"review timeout: {review_id} run={reviewer_run_id}")

    def _finish_review(self, p: dict[str, Any]) -> None:
        run_id = str(p.get("id") or "")
        req = self.store.get_review_by_run(run_id)
        if req is None:
            return
        self._cancel_timeout(str(req.get("id") or ""))
        run_status = str(p.get("status") or "")
        if run_status != "done":
            # Reviewer 自己没成功时，summary 里即使有 PASS 也不能放行。
            self._waiting(req["id"], f"reviewer run status={run_status or 'unknown'}")
            self._audit(f"review reviewer-run not done: {req['id']} "
                        f"status={run_status} run={run_id}")
            return
        parsed = parse_verdict(str(p.get("summary") or ""))
        if parsed is None:
            self.store.update_review_request(
                req["id"], status="error", verdict="",
                summary=str(p.get("summary") or "")[:2000],
                finished_at=str(p.get("finished_at") or ""))
            fields = {"review_status": "error"}
            if self.mode == "enforce":
                fields["status"] = "waiting_human"
            self.store.update_work_item(req["work_item_id"], **fields)
            self._audit(f"review parse error: {req['id']} run={run_id}")
            return
        verdict = parsed["verdict"]
        status = "passed" if verdict == "PASS" else "failed"
        findings = parsed.get("findings") or []
        self.store.update_review_request(
            req["id"], status=status, verdict=verdict,
            summary=str(parsed.get("summary") or "")[:2000],
            findings_json=json.dumps(findings, ensure_ascii=False)[:50_000],
            finished_at=str(p.get("finished_at") or ""))
        self.store.add_review_findings(req["id"], findings)
        if self.mode == "shadow":
            # Shadow: only review_status changes; delivery status stays untouched.
            # v0.32.0：delivery 不阻断，但 WorkItem 生命周期要收口（done + review_status）。
            self.store.update_work_item(req["work_item_id"],
                                        review_status=status, status="done")
        elif verdict == "PASS":
            self.store.update_work_item(req["work_item_id"],
                                        review_status="passed", status="done")
        else:
            self.store.update_work_item(req["work_item_id"], review_status="failed")
            self._rework(req, findings)
        self._audit(f"review {status}: {req['id']} run={run_id}")
        self._emit("review.finished", {"review_id": req["id"], "verdict": verdict,
                                       "work_item_id": req["work_item_id"]})

    def _rework(self, req: dict[str, Any], findings: list[dict[str, Any]]) -> None:
        """enforce: FAIL → changes_requested + one bounded rework run."""
        wid = str(req.get("work_item_id") or "")
        wi = self.store.get_work_item(wid)
        if wi is None:
            return
        failures = self.store.count_reviews_for_work_item(wid, "failed")
        if failures > self.max_rework:
            self.store.update_work_item(wid, status="waiting_human")
            self._audit(f"review rework exhausted: {wid} failures={failures}")
            return
        window_id = str(wi.get("window_id") or "")
        if not window_id or self.windows is None or self.windows.get(window_id) is None:
            self.store.update_work_item(wid, status="waiting_human")
            self._audit(f"review rework has no worker: {wid}")
            return
        lines = ["Reviewer 打回了这个任务，请修复后重新跑测试，不要新建任务。",
                 f"WorkItem: {wid}", f"任务: {wi.get('description')}",
                 "Blocking findings:"]
        for f in findings:
            if str(f.get("severity") or "").lower() != "blocking":
                continue
            lines.append(f"- {f.get('file') or f.get('path') or '?'}:"
                         f"{f.get('line') or '?'} {f.get('issue') or f.get('message') or ''}"
                         f"（{f.get('why') or f.get('evidence') or ''}）")
        try:
            handle = self.windows.dispatch_run(
                window_id=window_id, prompt="\n".join(lines), origin="rework",
                kind="prompt", urgent=True, sender="reviewer", work_item_id=wid)
        except Exception as e:  # noqa: BLE001
            logger.warning("rework dispatch failed", exc_info=True)
            self.store.update_work_item(wid, status="waiting_human")
            self._audit(f"review rework dispatch failed: {wid}: {e}")
            return
        self.store.update_work_item(
            wid, status="working", review_status="changes_requested",
            current_run_id=handle.run_id)
        self._audit(f"review rework dispatched: {wid} run={handle.run_id}")

    def _waiting(self, review_id: str, reason: str) -> None:
        self.store.update_review_request(
            review_id, status="waiting_human", summary=reason)
        req = self.store.get_review_request(review_id)
        if req:
            fields = {"review_status": "waiting_human"}
            if self.mode == "enforce":
                fields["status"] = "waiting_human"
            self.store.update_work_item(req["work_item_id"], **fields)
        self._audit(f"review waiting human: {review_id}: {reason}")
        # 待人工不是日志里的一行字——必须让人看见（ReportService 会写进对话/通道）。
        self._emit("review.waiting_human",
                   {"review_id": review_id,
                    "work_item_id": (req or {}).get("work_item_id", ""),
                    "reason": reason})

    def override(self, review_id: str, *, actor: str = "owner",
                 reason: str = "") -> dict[str, Any]:
        """人类放行：必须留 actor/reason，且只对未通过的请求生效。"""
        req = self.store.get_review_request(review_id)
        if req is None:
            raise ValueError(f"没有这个审核请求：{review_id}")
        if str(req.get("status") or "") not in ("failed", "error", "waiting_human"):
            raise ValueError(f"当前审核状态不可放行：{req.get('status')}")
        if not str(reason or "").strip():
            raise ValueError("人工放行必须填写 reason")
        self.store.update_review_request(
            review_id, status="overridden", verdict="OVERRIDE",
            summary=f"manual override by {actor}: {str(reason)[:1500]}")
        self.store.update_work_item(
            str(req.get("work_item_id") or ""),
            status="done", review_status="overridden")
        self._audit(f"review override: {review_id} actor={actor} reason={reason[:500]}")
        self._emit("review.overridden", {"review_id": review_id,
                                         "work_item_id": req.get("work_item_id"),
                                         "actor": actor, "reason": reason[:1000]})
        return self.store.get_review_request(review_id) or req

    def _review_prompt(self, wi: dict[str, Any], p: dict[str, Any]) -> str:
        return (
            "你是独立代码审查员，只读，不要改任何文件。\n"
            f"WorkItem: {wi.get('id')}\n标题: {wi.get('title')}\n"
            f"任务: {wi.get('description')}\n"
            f"执行摘要: {str(p.get('summary') or '')[:2000]}\n\n"
            "请检查工作区实际改动/测试结果（不要只信执行者总结），"
            "只输出一个 JSON：\n"
            '{"verdict":"PASS|FAIL","summary":"...","tests":[{"command":"...",'
            '"exit_code":0}],"findings":[{"severity":"blocking|nit","file":"...",'
            '"line":1,"issue":"...","why":"..."}]}\n'
            "FAIL 至少给一条 blocking finding；无法验证时请说明并 FAIL。")

    def _audit(self, detail: str) -> None:
        try:
            if self.db is not None:
                self.db.audit("system", "review", detail[:1000])
        except Exception:  # noqa: BLE001
            logger.debug("review audit failed", exc_info=True)

    def _emit(self, topic: str, payload: dict[str, Any]) -> None:
        if self.bus is None:
            return
        try:
            self.bus.emit(Event(type=topic, payload=payload))
        except Exception:  # noqa: BLE001
            logger.debug("review event emit failed", exc_info=True)

    def health(self) -> dict[str, Any]:
        return {"mode": self.mode, "window_id": self.window_id,
                "requests": (self.store.count_reviews()
                             if self.store is not None else 0),
                "waiting": (self.store.count_reviews("waiting_human")
                            if self.store is not None else 0)}
