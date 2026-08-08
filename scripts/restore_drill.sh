#!/usr/bin/env bash
# 备份→临时目录恢复演练：校验 integrity + alembic + 抽样相对路径文件存在。
# 不覆盖生产 data/；退出码非 0 表示演练失败。
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STAMP="$(date +%Y%m%d%H%M%S)"
DRILL_ROOT="${ROOT}/data/backups/_drill_${STAMP}"
mkdir -p "${DRILL_ROOT}"

echo "== 1) backup =="
bash "${ROOT}/scripts/backup.sh"
LATEST="$(ls -1dt "${ROOT}/data/backups"/[0-9]* 2>/dev/null | head -1 || true)"
if [[ -z "${LATEST}" ]]; then
  echo "no backup stamp found" >&2
  exit 1
fi
echo "using backup: ${LATEST}"

echo "== 2) restore into drill sandbox =="
mkdir -p "${DRILL_ROOT}/sqlite"
python3 - "${LATEST}/bid.db" <<'PY'
import sqlite3, sys
conn = sqlite3.connect(sys.argv[1])
row = conn.execute("PRAGMA integrity_check").fetchone()
conn.close()
if not row or row[0] != "ok":
    raise SystemExit(f"backup integrity_check failed: {row}")
print("backup integrity ok")
PY
cp -p "${LATEST}/bid.db" "${DRILL_ROOT}/sqlite/bid.db"
if [[ -f "${LATEST}/files.tgz" ]]; then
  tar -C "${DRILL_ROOT}" -xzf "${LATEST}/files.tgz"
fi

echo "== 3) assert alembic + sample file paths =="
python3 - "${DRILL_ROOT}/sqlite/bid.db" "${DRILL_ROOT}/files" <<'PY'
import sqlite3
import sys
from pathlib import Path

db_path, files_root = Path(sys.argv[1]), Path(sys.argv[2])
conn = sqlite3.connect(db_path)
cur = conn.execute("SELECT version_num FROM alembic_version").fetchone()
if not cur or not cur[0]:
    raise SystemExit("alembic_version missing in restored db")
print(f"alembic_version={cur[0]}")

missing = []
checked = 0

def resolve(raw: str) -> Path:
    p = Path(raw)
    if p.is_absolute():
        return p
    return files_root / p

for sql in (
    "SELECT path FROM source_files WHERE path IS NOT NULL LIMIT 50",
    "SELECT markdown_path FROM parse_results WHERE markdown_path IS NOT NULL LIMIT 50",
    "SELECT path FROM exports WHERE path IS NOT NULL LIMIT 50",
):
    try:
        rows = conn.execute(sql).fetchall()
    except sqlite3.OperationalError:
        continue
    for (raw,) in rows:
        if not raw:
            continue
        checked += 1
        if not resolve(str(raw)).is_file():
            missing.append(str(raw))

conn.close()
print(f"checked_paths={checked} missing={len(missing)}")
for raw in missing[:20]:
    print(f"MISSING: {raw}")
# 空库允许 0 checked；有抽样却过半缺失则失败
if checked > 0 and len(missing) > max(1, checked // 2):
    raise SystemExit(f"too many missing paths: {len(missing)}/{checked}")
print("restore drill ok")
PY

echo "== 4) cleanup drill sandbox =="
rm -rf "${DRILL_ROOT}"
echo "restore_drill passed (backup kept at ${LATEST})"
