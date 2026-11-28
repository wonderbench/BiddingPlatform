#!/usr/bin/env bash
# 备份 → 宿主机临时沙箱恢复演练：校验 integrity + alembic + 抽样文件路径存在。
# 不触碰现网数据；退出码非 0 表示演练失败。
#
# 用法：
#   bash scripts/restore_drill.sh              # local：演练 ./data
#   bash scripts/restore_drill.sh --compose    # 生产：经 Compose 容器备份命名卷后演练
#     [--compose-file FILE] [--env-file .env.prod] [--service api] [--backup-dir DIR]
#   bash scripts/restore_drill.sh --use <stamp|备份目录>   # 不新建备份，演练已有备份
set -euo pipefail
# shellcheck source=scripts/_backup_common.sh
source "$(dirname "$0")/_backup_common.sh"
ORIG_ARGS=("$@")
bp_parse_common_args "$@"

USE=""
set -- "${BP_ARGS[@]+"${BP_ARGS[@]}"}"
while [[ $# -gt 0 ]]; do
  case "$1" in
    --use) USE="$2"; shift ;;
    *) bp_die "未知参数: $1" ;;
  esac
  shift
done
bp_find_python

if [[ -n "${USE}" ]]; then
  if [[ -d "${USE}" ]]; then LATEST="$(cd "${USE}" && pwd)"; else LATEST="${BP_BACKUP_DIR}/${USE}"; fi
  [[ -d "${LATEST}" ]] || bp_die "找不到备份目录: ${LATEST}"
else
  echo "== 1) backup (${BP_MODE}) =="
  # 透传 --compose / --env-file 等通用参数；--use 不会出现在这里
  BACKUP_ARGS=()
  for a in "${ORIG_ARGS[@]+"${ORIG_ARGS[@]}"}"; do BACKUP_ARGS+=("$a"); done
  bash "${ROOT}/scripts/backup.sh" "${BACKUP_ARGS[@]+"${BACKUP_ARGS[@]}"}"
  LATEST="$(ls -1dt "${BP_BACKUP_DIR}"/[0-9]* 2>/dev/null | head -1 || true)"
  [[ -n "${LATEST}" ]] || bp_die "no backup stamp found"
fi
echo "using backup: ${LATEST}"

DRILL_ROOT="${BP_BACKUP_DIR}/_drill_$(date +%Y%m%d%H%M%S)"
mkdir -p "${DRILL_ROOT}/sqlite"
trap 'rm -rf "${DRILL_ROOT}"' EXIT

echo "== 2) restore into drill sandbox =="
[[ -f "${LATEST}/bid.db" ]] || bp_die "备份缺少 bid.db"
cp -p "${LATEST}/bid.db" "${DRILL_ROOT}/sqlite/bid.db"
if [[ -f "${LATEST}/files.tgz" ]]; then
  bp_tar_extract "${LATEST}/files.tgz" "${DRILL_ROOT}"
fi
mkdir -p "${DRILL_ROOT}/files"

echo "== 3) assert integrity + alembic + sample file paths =="
"${BP_PY}" - "${DRILL_ROOT}/sqlite/bid.db" "${DRILL_ROOT}/files" "${ROOT}/data/files" <<'PY'
import sqlite3
import sys
from pathlib import Path, PurePosixPath

db_path, files_root, local_files_root = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
conn = sqlite3.connect(db_path)
row = conn.execute("PRAGMA integrity_check").fetchone()
if not row or row[0] != "ok":
    raise SystemExit(f"integrity_check failed: {row}")
cur = conn.execute("SELECT version_num FROM alembic_version").fetchone()
if not cur or not cur[0]:
    raise SystemExit("alembic_version missing in restored db")
print(f"integrity ok, alembic_version={cur[0]}")

# 历史行可能存绝对路径：按已知 FILES_ROOT 前缀改写到沙箱
KNOWN_ROOTS = ["/data/files", local_files_root.replace("\\", "/")]


def resolve(raw: str) -> Path:
    norm = raw.replace("\\", "/")
    for root in KNOWN_ROOTS:
        root = root.rstrip("/")
        if root and (norm == root or norm.startswith(root + "/")):
            return files_root / norm[len(root) :].lstrip("/")
    if PurePosixPath(norm).is_absolute() or (len(norm) > 1 and norm[1] == ":"):
        return Path(raw)
    return files_root / norm


CHECKS = [
    ("source_files", "path"),
    ("parse_results", "markdown_path"),
    ("exports", "path"),
    ("knowledge_items", "path"),
    ("gallery_images", "path"),
    ("audit_projects", "tender_path"),
    ("audit_projects", "bid_path"),
]
missing: list[str] = []
checked = 0
for table, col in CHECKS:
    try:
        rows = conn.execute(
            f"SELECT {col} FROM {table} WHERE {col} IS NOT NULL AND {col} != '' LIMIT 50"
        ).fetchall()
    except sqlite3.OperationalError:
        continue
    t_missing = [str(r[0]) for r in rows if not resolve(str(r[0])).is_file()]
    checked += len(rows)
    missing.extend(f"{table}.{col}: {m}" for m in t_missing)
    if rows:
        print(f"  {table}.{col}: checked={len(rows)} missing={len(t_missing)}")
conn.close()

print(f"checked_paths={checked} missing={len(missing)}")
for m in missing[:20]:
    print(f"MISSING {m}")
# 空库允许 0 checked；有抽样却过半缺失则失败
if checked > 0 and len(missing) > max(1, checked // 2):
    raise SystemExit(f"too many missing paths: {len(missing)}/{checked}")
print("restore drill ok")
PY

echo "restore_drill passed (backup kept at ${LATEST})"
