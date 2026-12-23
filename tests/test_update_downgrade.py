# DogBuddyCn — update downgrade guard helpers (v0.32.0)
# Copyright (C) 2026 DogBuddyCn contributors — AGPL-3.0
from __future__ import annotations

import sys
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

import manage  # noqa: E402
from dogbuddy import __version__  # noqa: E402


def test_semver_orders_dotted_versions():
    assert manage._semver("0.32.0") > manage._semver("0.31.0")
    assert manage._semver("1.0") > manage._semver("0.99.9")
    assert manage._semver("0.32.0") == manage._semver("0.32")
    assert manage._semver("") == (0, 0, 0)


def test_version_at_commit_reads_head_and_old_tag():
    # Works on a git checkout regardless of OS console encoding (Chinese comments
    # in __init__.py broke a text=True read under GBK).
    head = manage._version_at_commit(REPO, "HEAD")
    assert head and manage._semver(head) >= manage._semver("0.32.0")
    # 仅当工作树里的 __init__.py 与 HEAD 一致时才要求相等（允许发版前未提交的版本号）。
    dirty = subprocess.run(
        ["git", "status", "--porcelain", "--", "dogbuddy/__init__.py"],
        cwd=str(REPO), capture_output=True, text=True, timeout=30).stdout.strip()
    if not dirty:
        assert head == __version__
    # b753466 is the 0.31.0 deployment commit in this repo's history.
    old = manage._version_at_commit(REPO, "8c92f5e")
    if old:
        assert manage._semver(old) < manage._semver(__version__)
