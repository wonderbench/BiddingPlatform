#!/usr/bin/env bash
# SQLite 在线备份 + 文件包；失败不静默成功。
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STAMP="$(date +%Y%m%d%H%M%S)"
DEST="${ROOT}/data/backups/${STAMP}"
DB="${ROOT}/data/sqlite/bid.db"
mkdir -p "${DEST}"

if [[ -f "${DB}" ]]; then
  # 使用 SQLite Online Backup API，避免 WAL 热拷贝不一致
  python3 - "${DB}" "${DEST}/bid.db" <<'PY'
import sqlite3
import sys

src, dst = sys.argv[1], sys.argv[2]
src_conn = sqlite3.connect(src)
dst_conn = sqlite3.connect(dst)
with dst_conn:
    src_conn.backup(dst_conn)
dst_conn.close()
src_conn.close()
# 完整性校验
check = sqlite3.connect(dst)
row = check.execute("PRAGMA integrity_check").fetchone()
check.close()
if not row or row[0] != "ok":
    raise SystemExit(f"backup integrity_check failed: {row}")
print(f"sqlite backup ok -> {dst}")
PY
else
  echo "warn: missing ${DB}" >&2
fi

if [[ -d "${ROOT}/data/files" ]]; then
  tar -C "${ROOT}/data" -czf "${DEST}/files.tgz" files
  # 简单校验：非空 tar
  if [[ ! -s "${DEST}/files.tgz" ]]; then
    echo "files.tgz empty or missing" >&2
    exit 1
  fi
fi

# 清单：便于 restore drill
{
  echo "stamp=${STAMP}"
  echo "db=$([ -f "${DEST}/bid.db" ] && echo yes || echo no)"
  echo "files=$([ -f "${DEST}/files.tgz" ] && echo yes || echo no)"
  if [[ -f "${DEST}/bid.db" ]]; then
    sqlite3 "${DEST}/bid.db" "SELECT version_num FROM alembic_version;" 2>/dev/null | sed 's/^/alembic_version=/' || true
  fi
} > "${DEST}/MANIFEST.txt"

echo "backup written to ${DEST}"
