#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PORT="${NOVWR_CHAPTER_UPDATE_SMOKE_PORT:-18082}"
TMP_DIR="$(mktemp -d)"
DB_PATH="$TMP_DIR/chapter-update.db"
DATA_DIR="$TMP_DIR/data"
SERVER_LOG="$TMP_DIR/server.log"
PID=""

cleanup() {
  set +e
  if [[ -n "$PID" ]]; then
    kill "$PID" >/dev/null 2>&1 || true
    wait "$PID" >/dev/null 2>&1 || true
  fi
  rm -rf "$TMP_DIR"
}

trap cleanup EXIT

require_command() {
  local cmd="$1"
  if ! command -v "$cmd" >/dev/null 2>&1; then
    echo "Missing required command: $cmd" >&2
    exit 1
  fi
}

wait_for_health() {
  local attempts="${1:-45}"
  for ((i=1; i<=attempts; i++)); do
    if curl -fsSL "http://127.0.0.1:${PORT}/api/health" | grep -q '"healthy"'; then
      echo "[chapter-update-smoke] health ok"
      return 0
    fi
    sleep 1
  done
  echo "[chapter-update-smoke] health check failed" >&2
  cat "$SERVER_LOG" >&2 || true
  return 1
}

request_json() {
  local method="$1"
  local path="$2"
  local body="$3"
  local response_file="$TMP_DIR/response.json"
  curl -sS -o "$response_file" -w '%{http_code}' \
    -X "$method" \
    -H 'Content-Type: application/json' \
    --data "$body" \
    "http://127.0.0.1:${PORT}${path}"
}

assert_chapter_state() {
  local expected_title="$1"
  local expected_content="$2"
  EXPECTED_TITLE="$expected_title" EXPECTED_CONTENT="$expected_content" python3 - <<'PY'
import os
import sqlite3

conn = sqlite3.connect(os.environ["DB_PATH"])
row = conn.execute(
    """
    SELECT title, content, source_chapter_number
    FROM chapters
    WHERE novel_id = 1 AND chapter_number = 26
    """
).fetchone()
conn.close()

assert row is not None, "Journey to the West chapter 26 is missing"
title, content, source_number = row
assert title == os.environ["EXPECTED_TITLE"], (title, os.environ["EXPECTED_TITLE"])
assert content == os.environ["EXPECTED_CONTENT"], (
    len(content),
    len(os.environ["EXPECTED_CONTENT"]),
)
assert source_number == 26
print(
    f"[chapter-update-smoke] db ok title={title!r} "
    f"content_len={len(content)} source_number={source_number}"
)
PY
}

require_command curl
require_command python3

cd "$ROOT_DIR"
. .venv/bin/activate

export DEPLOY_MODE=selfhost
export ENVIRONMENT=dev
export JWT_SECRET_KEY=chapter-update-smoke-secret
export DATABASE_URL="sqlite:///${DB_PATH}"
export SCNGS_DATA_DIR="$DATA_DIR"
export DB_PATH

python3 - <<'PY'
import os
from pathlib import Path

from app.testing.demo_database import copy_demo_test_db

copy_demo_test_db(Path(os.environ["DB_PATH"]))
PY

readarray -t ORIGINAL < <(
python3 - <<'PY'
import os
import sqlite3

conn = sqlite3.connect(os.environ["DB_PATH"])
row = conn.execute(
    """
    SELECT title, content
    FROM chapters
    WHERE novel_id = 1 AND chapter_number = 26
    """
).fetchone()
conn.close()
assert row is not None
print(row[0])
print(row[1].encode("utf-8").hex())
PY
)
ORIGINAL_TITLE="${ORIGINAL[0]}"
ORIGINAL_CONTENT="$(python3 -c 'import sys; print(bytes.fromhex(sys.argv[1]).decode(), end="")' "${ORIGINAL[1]}")"

python3 -m uvicorn app.main:app --host 127.0.0.1 --port "$PORT" >"$SERVER_LOG" 2>&1 &
PID="$!"

wait_for_health

echo "[chapter-update-smoke] case 1: title only"
status="$(request_json PUT "/api/novels/1/chapters/26" '{"title":"第二十六回测试标题"}')"
[[ "$status" == "200" ]]
assert_chapter_state "第二十六回测试标题" "$ORIGINAL_CONTENT"

echo "[chapter-update-smoke] case 2: content only with preset real chapter content"
payload="$(
  ORIGINAL_CONTENT="$ORIGINAL_CONTENT" python3 -c \
    'import json,os; print(json.dumps({"content": os.environ["ORIGINAL_CONTENT"]}, ensure_ascii=False))'
)"
status="$(request_json PUT "/api/novels/1/chapters/26" "$payload")"
[[ "$status" == "200" ]]
assert_chapter_state "第二十六回测试标题" "$ORIGINAL_CONTENT"

echo "[chapter-update-smoke] case 3: title + preset real chapter content"
payload="$(
  ORIGINAL_TITLE="$ORIGINAL_TITLE" ORIGINAL_CONTENT="$ORIGINAL_CONTENT" python3 -c \
    'import json,os; print(json.dumps({"title": os.environ["ORIGINAL_TITLE"], "content": os.environ["ORIGINAL_CONTENT"]}, ensure_ascii=False))'
)"
status="$(request_json PUT "/api/novels/1/chapters/26" "$payload")"
[[ "$status" == "200" ]]
assert_chapter_state "$ORIGINAL_TITLE" "$ORIGINAL_CONTENT"

echo "[chapter-update-smoke] case 4: empty payload"
status="$(request_json PUT "/api/novels/1/chapters/26" '{}')"
[[ "$status" == "400" ]]

echo "[chapter-update-smoke] ok"
