# DogBuddyCn — durable task-kernel repository
# Copyright (C) DogBuddyCn contributors — AGPL-3.0
"""SQLite repository for triggers, work items, outbox and the durable queue.

Why a separate class: `db.py` is already large and owns the connection. This
class reuses that connection (never opens a second one) but keeps the new
kernel tables out of the legacy DAO surface.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from typing import Any

from ..db import _now_iso, new_id
from ..redact import redact_obj, redact_text


def _json(value: Any) -> str:
    try:
        # 触发器/Outbox/决策/队列元数据都可能携带用户原文 —— 统一脱敏。
        return json.dumps(redact_obj(value), ensure_ascii=False)
    except Exception:  # noqa: BLE001
        return json.dumps(redact_text(str(value)), ensure_ascii=False)


def _loads(value: Any, default: Any) -> Any:
    try:
        return json.loads(value or "")
    except (TypeError, ValueError, json.JSONDecodeError):
        return default


class KernelStore:
    def __init__(self, db: Any):
        self.db = db
        self._conn = db._conn
        self._lock = db._lock

    # ------------------------------------------------------------- threads
    def ensure_thread(self, *, source: str, external_id: str, kind: str = "web",
                      title: str = "") -> dict[str, Any]:
        now = _now_iso()
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM threads WHERE source=? AND external_id=?",
                (source, external_id)).fetchone()
            if row is not None:
                return dict(row)
            tid = f"th-{new_id()[:10]}"
            self._conn.execute(
                "INSERT INTO threads(id,kind,source,external_id,title,status,"
                "created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)",
                (tid, kind, source, external_id, title[:200], "open", now, now))
            self._conn.commit()
        return {"id": tid, "kind": kind, "source": source,
                "external_id": external_id, "title": title[:200],
                "status": "open", "created_at": now, "updated_at": now}

    # ------------------------------------------------------------- triggers
    def record_trigger(self, *, source: str, external_id: str, thread_id: str,
                       kind: str, payload: dict[str, Any], dedupe_key: str,
                       status: str = "candidate") -> tuple[dict[str, Any], bool]:
        """Return (trigger, created). `dedupe_key` is UNIQUE.

        Duplicate delivery must be a no-op, not a second trigger.
        """
        now = _now_iso()
        with self._lock:
            existing = self._conn.execute(
                "SELECT * FROM triggers WHERE dedupe_key=?", (dedupe_key,)).fetchone()
            if existing is not None:
                return dict(existing), False
            tid = f"tr-{new_id()[:10]}"
            self._conn.execute(
                "INSERT INTO triggers(id,source,external_id,thread_id,kind,"
                "payload_json,dedupe_key,status,received_at,processed_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?)",
                (tid, source, external_id, thread_id, kind, _json(payload),
                 dedupe_key, status, now, ""))
            self._conn.commit()
        return {"id": tid, "source": source, "external_id": external_id,
                "thread_id": thread_id, "kind": kind, "payload": payload,
                "dedupe_key": dedupe_key, "status": status,
                "received_at": now, "processed_at": ""}, True

    def mark_trigger(self, trigger_id: str, status: str) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE triggers SET status=?, processed_at=? WHERE id=?",
                (status, _now_iso(), trigger_id))
            self._conn.commit()

    def count_triggers(self, status: str = "") -> int:
        q = "SELECT COUNT(*) FROM triggers"
        args: tuple = ()
        if status:
            q += " WHERE status=?"
            args = (status,)
        with self._lock:
            row = self._conn.execute(q, args).fetchone()
        return int(row[0] if row else 0)

    # ----------------------------------------------------------- work items
    def create_work_item(self, *, thread_id: str, title: str, description: str = "",
                         project_id: str = "", window_id: str = "",
                         created_by: str = "web", origin: str = "router",
                         review_required: bool = False) -> dict[str, Any]:
        now = _now_iso()
        wid = f"wi-{new_id()[:10]}"
        with self._lock:
            self._conn.execute(
                "INSERT INTO work_items(id,thread_id,title,description,status,"
                "project_id,window_id,current_run_id,created_by,created_at,"
                "updated_at,origin,review_required,review_status) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (wid, thread_id, redact_text(title)[:200],
                 redact_text(description)[:4000], "open",
                 project_id, window_id, "", created_by, now, now,
                 origin[:20], 1 if review_required else 0, ""))
            self._conn.commit()
        return self.get_work_item(wid) or {}

    def get_work_item(self, work_item_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM work_items WHERE id=?", (work_item_id,)).fetchone()
        return dict(row) if row else None

    def list_work_items(self, limit: int = 50,
                        origin: str = "") -> list[dict[str, Any]]:
        q = "SELECT * FROM work_items"
        args: list[Any] = []
        if origin:
            q += " WHERE origin=?"
            args.append(origin)
        q += " ORDER BY updated_at DESC LIMIT ?"
        args.append(int(limit))
        with self._lock:
            rows = self._conn.execute(q, args).fetchall()
        return [dict(r) for r in rows]

    def find_open_work_item(self, thread_id: str,
                            include_shadow: bool = False) -> dict[str, Any] | None:
        """Router 恢复任务时用；默认排除 Shadow 历史，避免误恢复聊天记录。"""
        q = ("SELECT * FROM work_items WHERE thread_id=? AND "
             "status IN ('open','working','waiting_human','changes_requested')")
        args: list[Any] = [thread_id]
        if not include_shadow:
            q += " AND origin!='shadow'"
        q += " ORDER BY updated_at DESC LIMIT 1"
        with self._lock:
            row = self._conn.execute(q, args).fetchone()
        return dict(row) if row else None

    def update_work_item(self, work_item_id: str, **fields: Any) -> dict[str, Any] | None:
        allowed = {"status", "window_id", "project_id", "current_run_id",
                   "review_required", "review_status", "origin", "title",
                   "description"}
        sets = [(k, v) for k, v in fields.items() if k in allowed]
        if not sets:
            return self.get_work_item(work_item_id)
        sets.append(("updated_at", _now_iso()))
        sql = "UPDATE work_items SET " + ",".join(f"{k}=?" for k, _ in sets) + " WHERE id=?"
        with self._lock:
            self._conn.execute(sql, [v for _, v in sets] + [work_item_id])
            self._conn.commit()
        return self.get_work_item(work_item_id)

    # ------------------------------------------------------- router decisions
    def record_router_decision(self, *, trigger_id: str, thread_id: str,
                               action: str, decision: dict[str, Any],
                               reason: str = "", work_item_id: str = "",
                               window_id: str = "", model: str = ""
                               ) -> tuple[dict[str, Any], bool]:
        """Idempotent by trigger_id. Returns (decision, created)."""
        now = _now_iso()
        with self._lock:
            existing = self._conn.execute(
                "SELECT * FROM router_decisions WHERE trigger_id=?",
                (trigger_id,)).fetchone()
            if existing is not None:
                return dict(existing), False
            rid = f"rd-{new_id()[:10]}"
            self._conn.execute(
                "INSERT INTO router_decisions(id,trigger_id,thread_id,action,"
                "work_item_id,window_id,decision_json,reason,model,created_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?)",
                (rid, trigger_id, thread_id, action, work_item_id, window_id,
                 _json(decision), reason[:1000], model, now))
            self._conn.commit()
        return {"id": rid, "trigger_id": trigger_id, "thread_id": thread_id,
                "action": action, "work_item_id": work_item_id,
                "window_id": window_id, "decision_json": _json(decision),
                "reason": reason[:1000], "model": model, "created_at": now}, True

    def get_router_decision(self, trigger_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM router_decisions WHERE trigger_id=?",
                (trigger_id,)).fetchone()
        return dict(row) if row else None

    def count_router_decisions(self) -> int:
        with self._lock:
            row = self._conn.execute("SELECT COUNT(*) FROM router_decisions").fetchone()
        return int(row[0] if row else 0)

    # --------------------------------------------------------------- reviews
    def create_review_request(self, *, work_item_id: str, run_id: str,
                              reviewer_window_id: str = "",
                              status: str = "queued") -> tuple[dict[str, Any], bool]:
        """Idempotent by run_id: a replayed run.finished never creates two reviews."""
        now = _now_iso()
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM review_requests WHERE run_id=?", (run_id,)).fetchone()
            if row is not None:
                return dict(row), False
            rid = f"rv-{new_id()[:10]}"
            self._conn.execute(
                "INSERT INTO review_requests(id,work_item_id,run_id,status,"
                "reviewer_window_id,created_at) VALUES(?,?,?,?,?,?)",
                (rid, work_item_id, run_id, status, reviewer_window_id, now))
            self._conn.commit()
            row = self._conn.execute(
                "SELECT * FROM review_requests WHERE id=?", (rid,)).fetchone()
        return dict(row), True

    def get_review_request(self, review_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM review_requests WHERE id=?", (review_id,)).fetchone()
        return dict(row) if row else None

    def get_review_by_run(self, run_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM review_requests WHERE reviewer_run_id=? "
                "ORDER BY created_at DESC LIMIT 1", (run_id,)).fetchone()
        return dict(row) if row else None

    def get_review_by_source_run(self, run_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM review_requests WHERE run_id=?", (run_id,)).fetchone()
        return dict(row) if row else None

    def update_review_request(self, review_id: str, **fields: Any) -> dict[str, Any] | None:
        allowed = {"status", "verdict", "reviewer_run_id", "reviewer_window_id",
                   "reviewer_model", "attempt", "summary", "findings_json",
                   "finished_at"}
        sets = [(k, v) for k, v in fields.items() if k in allowed]
        if not sets:
            return self.get_review_request(review_id)
        sql = "UPDATE review_requests SET " + ",".join(f"{k}=?" for k, _ in sets) \
              + " WHERE id=?"
        with self._lock:
            self._conn.execute(sql, [v for _, v in sets] + [review_id])
            self._conn.commit()
        return self.get_review_request(review_id)

    def add_review_findings(self, review_id: str,
                            findings: list[dict[str, Any]]) -> None:
        now = _now_iso()
        with self._lock:
            for f in findings:
                try:
                    line = int(f.get("line") or 0)
                except (TypeError, ValueError):
                    line = 0
                self._conn.execute(
                    "INSERT INTO review_findings(id,review_id,severity,path,line,"
                    "message,evidence,created_at) VALUES(?,?,?,?,?,?,?,?)",
                    (f"rf-{new_id()[:10]}", review_id,
                     str(f.get("severity") or "blocking")[:20],
                     str(f.get("file") or f.get("path") or "")[:500], line,
                     str(f.get("issue") or f.get("message") or "")[:2000],
                     str(f.get("why") or f.get("evidence") or "")[:4000], now))
            self._conn.commit()

    def list_review_findings(self, review_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM review_findings WHERE review_id=? ORDER BY id",
                (review_id,)).fetchall()
        return [dict(r) for r in rows]

    def list_review_requests(self, limit: int = 50,
                             status: str = "") -> list[dict[str, Any]]:
        q = "SELECT * FROM review_requests"
        args: list[Any] = []
        if status:
            q += " WHERE status=?"
            args.append(status)
        q += " ORDER BY created_at DESC LIMIT ?"
        args.append(int(limit))
        with self._lock:
            rows = self._conn.execute(q, args).fetchall()
        return [dict(r) for r in rows]

    def count_reviews_for_work_item(self, work_item_id: str,
                                    status: str = "") -> int:
        q = "SELECT COUNT(*) FROM review_requests WHERE work_item_id=?"
        args: list[Any] = [work_item_id]
        if status:
            q += " AND status=?"
            args.append(status)
        with self._lock:
            row = self._conn.execute(q, args).fetchone()
        return int(row[0] if row else 0)

    def count_reviews(self, status: str = "") -> int:
        q = "SELECT COUNT(*) FROM review_requests"
        args: tuple = ()
        if status:
            q += " WHERE status=?"
            args = (status,)
        with self._lock:
            row = self._conn.execute(q, args).fetchone()
        return int(row[0] if row else 0)

    # -------------------------------------------------------------- mandates
    def create_mandate(self, *, work_item_id: str, scope: str = "web",
                       allowed_actions: list[str] | None = None,
                       budget: dict[str, Any] | None = None,
                       actor_id: str = "owner", expires_at: str = "") -> dict[str, Any]:
        mid = f"md-{new_id()[:10]}"
        with self._lock:
            self._conn.execute(
                "INSERT INTO mandates(id,work_item_id,policy_version,scope,"
                "allowed_actions_json,budget_json,actor_id,expires_at,status) "
                "VALUES(?,?,?,?,?,?,?,?,?)",
                (mid, work_item_id, "0.19", scope,
                 _json(allowed_actions or []), _json(budget or {}),
                 actor_id, expires_at, "active"))
            self._conn.commit()
        return {"id": mid, "work_item_id": work_item_id, "scope": scope,
                "allowed_actions": allowed_actions or [], "budget": budget or {},
                "actor_id": actor_id, "expires_at": expires_at, "status": "active"}

    def get_active_mandate(self, work_item_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM mandates WHERE work_item_id=? AND status='active' "
                "ORDER BY id DESC LIMIT 1", (work_item_id,)).fetchone()
        return dict(row) if row else None

    def subscribe(self, *, work_item_id: str, thread_id: str,
                  created_by: str = "web") -> None:
        with self._lock:
            self._conn.execute(
                "INSERT OR IGNORE INTO subscriptions(work_item_id,thread_id,"
                "created_at,created_by) VALUES(?,?,?,?)",
                (work_item_id, thread_id, _now_iso(), created_by))
            self._conn.commit()

    # --------------------------------------------------------------- outbox
    def enqueue_outbox(self, topic: str, payload: dict[str, Any],
                       *, ref_id: str = "", event_id: str = "") -> str:
        oid = event_id or f"ob-{new_id()[:10]}"
        now = _now_iso()
        with self._lock:
            self._conn.execute(
                "INSERT OR IGNORE INTO outbox_events(id,topic,ref_id,payload_json,"
                "status,attempts,next_at,created_at,sent_at) VALUES(?,?,?,?,?,?,?,?,?)",
                (oid, topic, ref_id, _json(payload), "pending", 0, now, now, ""))
            self._conn.commit()
        return oid

    def has_outbox(self, event_id: str) -> bool:
        with self._lock:
            row = self._conn.execute(
                "SELECT 1 FROM outbox_events WHERE id=?", (event_id,)).fetchone()
        return row is not None

    def pending_outbox(self, limit: int = 100) -> list[dict[str, Any]]:
        now = _now_iso()
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM outbox_events WHERE status='pending' AND "
                "(next_at='' OR next_at<=?) ORDER BY created_at LIMIT ?",
                (now, int(limit))).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["payload"] = _loads(d.get("payload_json"), {})
            out.append(d)
        return out

    def mark_outbox_sent(self, event_id: str) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE outbox_events SET status='sent', sent_at=? WHERE id=?",
                (_now_iso(), event_id))
            self._conn.commit()

    def mark_outbox_failed(self, event_id: str, delay_s: float = 30.0) -> int:
        nxt = (datetime.now(timezone.utc) + timedelta(seconds=max(1.0, delay_s))).isoformat()
        with self._lock:
            self._conn.execute(
                "UPDATE outbox_events SET attempts=attempts+1, next_at=? WHERE id=?",
                (nxt, event_id))
            self._conn.commit()
            row = self._conn.execute(
                "SELECT attempts FROM outbox_events WHERE id=?", (event_id,)).fetchone()
        return int(row[0] if row else 0)

    def count_pending_outbox(self) -> int:
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) FROM outbox_events WHERE status='pending'").fetchone()
        return int(row[0] if row else 0)

    # ----------------------------------------------------------- task queue
    def enqueue_task(self, task: Any) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO task_queue(id,window_id,kind,prompt,job_id,"
                "urgent,llm_profile,meta_json,priority,dedupe_key,work_item_id,"
                "status,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (task.id, task.window_id, task.kind, redact_text(task.prompt),
                 task.job_id or "",
                 int(bool(task.urgent)), task.llm_profile, _json(task.meta),
                 int(getattr(task, "priority", 0) or 0),
                 getattr(task, "dedupe_key", "") or "",
                 getattr(task, "work_item_id", "") or "", "queued",
                 _now_iso(), _now_iso()))
            self._conn.commit()

    def mark_task_running(self, task_id: str) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE task_queue SET status='running', updated_at=? WHERE id=?",
                (_now_iso(), task_id))
            self._conn.commit()

    def finish_task(self, task_id: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM task_queue WHERE id=?", (task_id,))
            self._conn.commit()

    def queued_tasks(self, window_id: str = "", limit: int = 200) -> list[dict[str, Any]]:
        q = "SELECT * FROM task_queue WHERE status='queued'"
        args: list[Any] = []
        if window_id:
            q += " AND window_id=?"
            args.append(window_id)
        q += " ORDER BY priority DESC, created_at LIMIT ?"
        args.append(int(limit))
        with self._lock:
            rows = self._conn.execute(q, args).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["meta"] = _loads(d.get("meta_json"), {})
            out.append(d)
        return out

    def count_queued(self) -> int:
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) FROM task_queue WHERE status='queued'").fetchone()
        return int(row[0] if row else 0)

    # ------------------------------------------------------------ resources
    def create_resource(self, *, window_id: str, kind: str, title: str,
                        summary: str, body: str = "", work_item_id: str = "",
                        parent_id: str = "", storage_ref: str = "") -> dict[str, Any]:
        """Archive evidence BEFORE compaction drops the original messages.

        Full body stays in SQLite (bounded by caller); prompt only gets the
        summary card. `read_resource` pages the body back on demand.
        """
        rid = f"rs-{new_id()[:10]}"
        body = str(body or "")
        now = _now_iso()
        with self._lock:
            self._conn.execute(
                "INSERT INTO resources(id,work_item_id,window_id,kind,title,"
                "summary,body,storage_ref,size_bytes,token_estimate,parent_id,"
                "created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (rid, work_item_id, window_id, kind[:40], title[:200],
                 summary[:1000], body, storage_ref,
                 len(body.encode("utf-8")), max(1, len(body) // 3),
                 parent_id, now))
            self._conn.commit()
        return {"id": rid, "work_item_id": work_item_id, "window_id": window_id,
                "kind": kind, "title": title[:200], "summary": summary[:1000],
                "size_bytes": len(body.encode("utf-8")),
                "token_estimate": max(1, len(body) // 3), "created_at": now}

    def list_resources(self, window_id: str = "", limit: int = 8,
                       work_item_id: str = "") -> list[dict[str, Any]]:
        q = "SELECT id,work_item_id,window_id,kind,title,summary,storage_ref," \
            "size_bytes,token_estimate,parent_id,created_at FROM resources WHERE 1=1"
        args: list[Any] = []
        if window_id:
            q += " AND (window_id=? OR window_id='')"
            args.append(window_id)
        if work_item_id:
            q += " AND work_item_id=?"
            args.append(work_item_id)
        q += " ORDER BY created_at DESC LIMIT ?"
        args.append(max(1, int(limit)))
        with self._lock:
            rows = self._conn.execute(q, args).fetchall()
        return [dict(r) for r in rows]

    def get_resource(self, resource_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM resources WHERE id=?", (resource_id,)).fetchone()
        return dict(row) if row else None

    def count_resources(self, window_id: str = "") -> int:
        q = "SELECT COUNT(*) FROM resources"
        args: tuple = ()
        if window_id:
            q += " WHERE window_id=? OR window_id=''"
            args = (window_id,)
        with self._lock:
            row = self._conn.execute(q, args).fetchone()
        return int(row[0] if row else 0)

    # ------------------------------------------------------- cache diagnostics
    def record_cache_diag(self, *, run_id: str, window_id: str, model: str,
                          system_hash: str, dynamic_hash: str, prefix_hash: str,
                          tool_hash: str, cache_hit: int = 0,
                          cache_miss: int = 0, reset_reason: str = "",
                          request_hash: str = "",
                          message_hashes: list[str] | None = None,
                          message_roles: list[str] | None = None,
                          dynamic_parts: dict[str, str] | None = None
                          ) -> dict[str, Any]:
        """Persist one request shape and compare it with the same window's last."""
        hashes = [str(x) for x in (message_hashes or [])]
        roles = [str(x) for x in (message_roles or [])]
        parts = {str(k): str(v) for k, v in (dynamic_parts or {}).items()}
        now = _now_iso()
        with self._lock:
            prev_row = self._conn.execute(
                "SELECT * FROM cache_diagnostics WHERE window_id=? "
                "ORDER BY created_at DESC LIMIT 1", (window_id[:80],)).fetchone()
            prev = dict(prev_row) if prev_row else None

        shared = 0
        prev_hashes: list[str] = []
        if prev:
            try:
                prev_hashes = [str(x) for x in json.loads(
                    prev.get("message_hashes") or "[]")]
            except (TypeError, ValueError, json.JSONDecodeError):
                prev_hashes = []
        for a, b in zip(prev_hashes, hashes):
            if a != b:
                break
            shared += 1
        first_idx = shared if shared < len(hashes) else -1
        first_role = roles[first_idx] if 0 <= first_idx < len(roles) else ""

        reason = ""
        if prev:
            if str(prev.get("model") or "") != str(model or ""):
                reason = "model_switch"
            elif str(prev.get("tool_hash") or "") != str(tool_hash or ""):
                reason = "tool_order_changed"
            else:
                prev_parts: dict[str, str] = {}
                try:
                    prev_parts = json.loads(prev.get("dynamic_parts_json") or "{}")
                except (TypeError, ValueError, json.JSONDecodeError):
                    prev_parts = {}
                for key, label in (("compaction", "compaction"),
                                   ("skills", "skill_changed"),
                                   ("memory", "memory_changed"),
                                   ("resources", "resources_changed"),
                                   ("workstation", "workstation_changed")):
                    if str(prev_parts.get(key) or "") != parts.get(key, ""):
                        reason = label
                        break
                if not reason and prev_hashes:
                    if shared == 0:
                        reason = "history_rewritten"
                    elif shared < min(len(prev_hashes), len(hashes)):
                        reason = "history_changed"
                if not reason and str(prev.get("system_hash") or "") != system_hash:
                    reason = "system_changed"
        else:
            reason = "first_request"
        if reset_reason:
            reason = str(reset_reason)[:80]

        prefix_src = json.dumps(hashes[:shared], ensure_ascii=False)
        phash = hashlib.sha256(prefix_src.encode("utf-8")).hexdigest()[:16] \
            if hashes else prefix_hash
        diag_id = f"cd-{new_id()[:10]}"
        with self._lock:
            self._conn.execute(
                "INSERT INTO cache_diagnostics(id,run_id,window_id,model,"
                "system_hash,dynamic_hash,prefix_hash,tool_hash,cache_hit,"
                "cache_miss,reset_reason,created_at,prev_id,request_hash,"
                "shared_prefix_messages,first_changed_index,first_changed_role,"
                "message_hashes,dynamic_parts_json) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (diag_id, run_id[:80], window_id[:80], model[:160],
                 system_hash, dynamic_hash, phash, tool_hash,
                 int(cache_hit or 0), int(cache_miss or 0), reason[:80], now,
                 str(prev.get("id") or "") if prev else "",
                 request_hash, shared, first_idx, first_role,
                 json.dumps(hashes, ensure_ascii=False),
                 json.dumps(parts, ensure_ascii=False)))
            self._conn.commit()
        return {"id": diag_id, "reset_reason": reason,
                "shared_prefix_messages": shared,
                "first_changed_index": first_idx, "first_changed_role": first_role}

    def update_cache_diag(self, diag_id: str, *, cache_hit: int,
                          cache_miss: int) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE cache_diagnostics SET cache_hit=?, cache_miss=? WHERE id=?",
                (int(cache_hit or 0), int(cache_miss or 0), diag_id))
            self._conn.commit()

    def latest_runtime_snapshot(self, window_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM runtime_snapshots WHERE window_id=? "
                "ORDER BY created_at DESC, rowid DESC LIMIT 1",
                (str(window_id),)).fetchone()
        return dict(row) if row else None

    def create_runtime_snapshot(self, *, window_id: str, content_hash: str,
                                content: str, before_message_id: int
                                ) -> dict[str, Any]:
        now = _now_iso()
        sid = f"rs-{new_id()[:10]}"
        with self._lock:
            prev = self._conn.execute(
                "SELECT * FROM runtime_snapshots WHERE window_id=? "
                "ORDER BY created_at DESC, rowid DESC LIMIT 1",
                (str(window_id),)).fetchone()
            self._conn.execute(
                "INSERT INTO runtime_snapshots(id,window_id,content_hash,content,"
                "before_message_id,superseded_by,created_at) VALUES(?,?,?,?,?,?,?)",
                (sid, str(window_id), content_hash, content,
                 int(before_message_id or 0), "", now))
            if prev is not None:
                self._conn.execute(
                    "UPDATE runtime_snapshots SET superseded_by=? WHERE id=?",
                    (sid, prev["id"]))
            self._conn.commit()
            row = self._conn.execute(
                "SELECT * FROM runtime_snapshots WHERE id=?", (sid,)).fetchone()
        return dict(row) if row else {}

    def list_runtime_snapshots(self, window_id: str,
                               limit: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM runtime_snapshots WHERE window_id=? "
                "ORDER BY created_at ASC, rowid ASC LIMIT ?",
                (str(window_id), int(limit))).fetchall()
        return [dict(r) for r in rows]

    def list_cache_diags(self, limit: int = 50,
                         window_id: str = "") -> list[dict[str, Any]]:
        q = "SELECT * FROM cache_diagnostics"
        args: list[Any] = []
        if window_id:
            q += " WHERE window_id=?"
            args.append(str(window_id))
        q += " ORDER BY created_at DESC, rowid DESC LIMIT ?"
        args.append(int(limit))
        with self._lock:
            rows = self._conn.execute(q, args).fetchall()
        return [dict(r) for r in rows]

    def cache_diag_summary(self, window_id: str = "") -> dict[str, Any]:
        where = " WHERE window_id=?" if window_id else ""
        args: tuple = (str(window_id),) if window_id else ()
        with self._lock:
            rows = self._conn.execute(
                "SELECT reset_reason, COUNT(*) AS n, "
                "SUM(cache_hit) AS hit, SUM(cache_miss) AS miss "
                f"FROM cache_diagnostics{where} GROUP BY reset_reason", args).fetchall()
            total = self._conn.execute(
                f"SELECT COUNT(*) FROM cache_diagnostics{where}", args).fetchone()
        reasons = {str(r[0] or "unknown"): int(r[1] or 0) for r in rows}
        hit = sum(int(r[2] or 0) for r in rows)
        miss = sum(int(r[3] or 0) for r in rows)
        return {"sample": int(total[0] if total else 0),
                "cache_hit_tokens": hit, "cache_miss_tokens": miss,
                "hit_rate": (hit / (hit + miss)) if (hit + miss) else 0.0,
                "reset_reasons": reasons}

    def latest_cache_diag(self, run_id: str = "",
                          window_id: str = "") -> dict[str, Any] | None:
        q = "SELECT * FROM cache_diagnostics WHERE 1=1"
        args: list[Any] = []
        if run_id:
            q += " AND run_id=?"
            args.append(run_id)
        if window_id:
            q += " AND window_id=?"
            args.append(window_id)
        q += " ORDER BY created_at DESC LIMIT 1"
        with self._lock:
            row = self._conn.execute(q, args).fetchone()
        return dict(row) if row else None

    # --------------------------------------------------------------- health
    def health(self) -> dict[str, Any]:
        return {"triggers": self.count_triggers(),
                "triggers_candidate": self.count_triggers("candidate"),
                "work_items": len(self.list_work_items(limit=1000)),
                "queued_tasks": self.count_queued(),
                "outbox_pending": self.count_pending_outbox(),
                "resources": self.count_resources(),
                "router_decisions": self.count_router_decisions(),
                "reviews": self.count_reviews(),
                "reviews_waiting": self.count_reviews("waiting_human"),
                "cache_diag": self.latest_cache_diag()}
