#!/usr/bin/env bash
# DogBuddyCn — local desktop harness launcher
set -euo pipefail
cd "$(dirname "$0")"
PY="./.venv/bin/python"
[ -x "$PY" ] || PY="${DOGBUDDY_VENV:-/var/lib/dogbuddy/venv}/bin/python"
[ -x "$PY" ] || PY="python3"
exec "$PY" manage.py desktop "$@"
