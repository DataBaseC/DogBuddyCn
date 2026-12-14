#!/usr/bin/env python3
# DogBuddyCn — one-off secret scrub for data written before redaction existed
# Copyright (C) 2026 DogBuddyCn contributors — AGPL-3.0
"""Scrub leaked credentials from existing messages / audit / logs.

2026-12-14: an admin agent ran `server_exec cat /etc/dogbuddy/config.yaml` and
injected the output into a worker context. Messages (worker 3923, admin
3657/502/...), backups and access logs then contained the LLM API key, the web
auth token and the web password. `redact.py` stops *new* writes; this script
cleans what already exists.

Usage:
    python scripts/scrub_secrets.py --config /etc/dogbuddy/config.yaml --apply
    python scripts/scrub_secrets.py --config ... --apply \
        --extra-file /etc/serverpanel/logs/apps/dogbuddy.log \
        --extra-file /etc/serverpanel/audit/audit-20261031.jsonl

Without `--apply` it only reports what would change (no writes).
"""
from __future__ import annotations

import argparse
import os
import shutil
import sqlite3
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from dogbuddy.config import load_config  # noqa: E402
from dogbuddy.redact import REDACTED, collect_secrets, redact_text, register_secrets  # noqa: E402

# Tables whose contents are literal config storage — must stay raw or the app breaks.
SKIP_TABLES = {"config", "models", "schema_version", "sqlite_sequence"}


def _sqlite_backup(db_path: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    src = sqlite3.connect(db_path)
    dst = sqlite3.connect(str(dest))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()


def _running_app_pids() -> list[str]:
    """Best-effort: detect a live `dogbuddy.main` (Linux /proc). The scrub must
    run with the service stopped — writing 100+ rows concurrently with the app
    is how 2026-12-14 ended in a WAL-vs-restore mismatch. Use --allow-running
    only if you really know what you are doing."""
    pids: list[str] = []
    proc = Path("/proc")
    if not proc.is_dir():
        return pids
    for d in proc.iterdir():
        if not d.name.isdigit():
            continue
        try:
            raw = (d / "cmdline").read_bytes()
        except OSError:
            continue
        if b"dogbuddy.main" in raw and str(os.getpid()) != d.name:
            pids.append(d.name)
    return pids


def scrub_db(db_path: str, dry_run: bool, report: list[str]) -> int:
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    changed_rows = 0
    try:
        tables = [r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
        for table in tables:
            if table in SKIP_TABLES:
                continue
            cols = [r[1] for r in con.execute(f'PRAGMA table_info("{table}")')]
            text_cols = [c for c in cols if c not in ("id",)]
            rows = con.execute(f'SELECT rowid AS _rid, * FROM "{table}"').fetchall()
            for row in rows:
                updates = {}
                for col in text_cols:
                    val = row[col]
                    if not isinstance(val, str):
                        continue
                    new = redact_text(val)
                    if new != val:
                        updates[col] = new
                if not updates:
                    continue
                changed_rows += 1
                if dry_run:
                    report.append(f"DB {table} rowid={row['_rid']} cols={sorted(updates)}")
                else:
                    sets = ", ".join(f'"{c}"=?' for c in updates)
                    con.execute(f'UPDATE "{table}" SET {sets} WHERE rowid=?',
                                (*updates.values(), row["_rid"]))
            if dry_run:
                # print summary per table later via report len
                pass
        if not dry_run:
            con.commit()
    finally:
        con.close()
    return changed_rows


def scrub_file(path: Path, dry_run: bool, report: list[str]) -> int:
    try:
        raw = path.read_bytes()
    except OSError as e:
        report.append(f"FILE {path} unreadable: {e}")
        return 0
    text = raw.decode("utf-8", "replace")
    new = redact_text(text)
    if new == text:
        return 0
    report.append(f"FILE {path}: {text.count(REDACTED)} existing redactions, "
                  f"{len(text) - len(new)} chars redacted")
    if dry_run:
        return 1
    try:
        mode = path.stat().st_mode
    except OSError:
        mode = None
    tmp = path.with_name(path.name + ".scrub.tmp")
    tmp.write_text(new, encoding="utf-8")
    try:
        if mode is not None:
            os.chmod(tmp, mode & 0o777)
        os.replace(tmp, path)
    except OSError:
        tmp.unlink(missing_ok=True)
        raise
    return 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="scrub leaked secrets from DB + logs")
    ap.add_argument("--config", default=os.environ.get("DOGBUDDY_CONFIG", "/etc/dogbuddy/config.yaml"))
    ap.add_argument("--db", default="")
    ap.add_argument("--apply", action="store_true", help="write changes (default: dry-run)")
    ap.add_argument("--extra-file", action="append", default=[], help="extra log/audit file to scrub")
    ap.add_argument("--no-backup", action="store_true")
    ap.add_argument("--allow-running", action="store_true",
                    help="scrub even if a dogbuddy process is live (NOT recommended)")
    args = ap.parse_args(argv)

    cfg = load_config(args.config)
    live = _running_app_pids()
    if live and not args.allow_running and not args.apply:
        print(f"WARNING: DogBuddy is running (pid {', '.join(live)}).")
        print("Stop it first (`serverpanel --apps stop dogbuddy` / `manage.py stop`),")
        print("run with --apply, then start it again. Dry-run is allowed.")
    elif live and not args.allow_running and args.apply:
        print(f"REFUSING --apply while DogBuddy is running (pid {', '.join(live)}).")
        print("Stop it first, or pass --allow-running (not recommended).")
        return 2
    secrets = collect_secrets(cfg)
    register_secrets(config=cfg)
    db_path = args.db or cfg.db_path
    report: list[str] = []
    print(f"known secrets: {len(secrets)} (values never printed)")
    print(f"db: {db_path}")
    if Path(db_path).exists():
        if args.apply and not args.no_backup:
            stamp = __import__("time").strftime("%Y%m%d-%H%M%S")
            dest = Path(cfg.paths.data) / "backups" / f"pre-scrub-{stamp}.db"
            _sqlite_backup(db_path, dest)
            print(f"backup: {dest}")
        n = scrub_db(db_path, dry_run=not args.apply, report=report)
        print(f"db rows {'would change' if not args.apply else 'changed'}: {n}")
    else:
        print("db not found; skipped")

    logs = [Path(cfg.paths.data) / "logs" / "dogbuddy.log"]
    logs += [Path(p) for p in args.extra_file]
    seen = set()
    for p in logs:
        if str(p) in seen or not p.exists():
            continue
        seen.add(str(p))
        scrub_file(p, dry_run=not args.apply, report=report)

    for line in report[:60]:
        print("  " + line)
    if len(report) > 60:
        print(f"  … {len(report) - 60} more")
    if not args.apply:
        print("dry-run only; re-run with --apply to write")
    else:
        print("done")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
