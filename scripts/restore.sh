#!/usr/bin/env bash
# 从 data/backups/<stamp> 恢复 SQLite 与 files（覆盖当前数据，慎用）。
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STAMP="${1:-}"
if [[ -z "${STAMP}" ]]; then
  echo "usage: $0 <backup-stamp>" >&2
  echo "available:" >&2
  ls -1 "${ROOT}/data/backups" 2>/dev/null || true
  exit 1
fi
SRC="${ROOT}/data/backups/${STAMP}"
if [[ ! -d "${SRC}" ]]; then
  echo "missing backup dir: ${SRC}" >&2
  exit 1
fi
if [[ ! -f "${SRC}/bid.db" ]]; then
  echo "missing ${SRC}/bid.db" >&2
  exit 1
fi

mkdir -p "${ROOT}/data/sqlite"
# 恢复前校验备份库
python3 - "${SRC}/bid.db" <<'PY'
import sqlite3, sys
conn = sqlite3.connect(sys.argv[1])
row = conn.execute("PRAGMA integrity_check").fetchone()
conn.close()
if not row or row[0] != "ok":
    raise SystemExit(f"refuse restore: integrity_check={row}")
PY

cp -p "${SRC}/bid.db" "${ROOT}/data/sqlite/bid.db"
# 清理可能残留的 WAL/SHM，避免与恢复库错配
rm -f "${ROOT}/data/sqlite/bid.db-wal" "${ROOT}/data/sqlite/bid.db-shm"

if [[ -f "${SRC}/files.tgz" ]]; then
  mkdir -p "${ROOT}/data"
  tar -C "${ROOT}/data" -xzf "${SRC}/files.tgz"
fi

echo "restored from ${SRC}"
