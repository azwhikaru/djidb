#!/usr/bin/env sh
set -eu

REPO_ROOT="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
LOG_DIR="$REPO_ROOT/data/logs"
mkdir -p "$LOG_DIR"
LOG_FILE="$LOG_DIR/sync.log"

cd "$REPO_ROOT"
printf '[%s] starting collector run\n' "$(date '+%Y-%m-%d %H:%M:%S')" >> "$LOG_FILE"
python3 -m collector run "$@" >> "$LOG_FILE" 2>&1
RC=$?
printf '[%s] finished with exit code %d\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$RC" >> "$LOG_FILE"
exit "$RC"
