#!/usr/bin/env bash
# SQLite 在线备份 + 文件包；任何一步失败都以非 0 退出，不产出"假成功"备份。
#
# 用法：
#   bash scripts/backup.sh                 # local：备份宿主机 ./data（裸跑或 docker-compose.yml）
#   bash scripts/backup.sh --compose       # 生产：经 docker-compose.prod.yml 的 api 容器备份命名卷 /data
#     [--compose-file FILE] [--env-file .env.prod] [--service api] [--backup-dir DIR]
#     [--keep N]                         # 成功后仅保留最新 N 份数字时间戳备份；默认全部保留
#
# 产物：<backup-dir>/<stamp>/{bid.db, files.tgz?, MANIFEST.txt}，默认 backup-dir=./data/backups
set -euo pipefail
# shellcheck source=scripts/_backup_common.sh
source "$(dirname "$0")/_backup_common.sh"
bp_parse_common_args "$@"
KEEP=""
set -- "${BP_ARGS[@]+"${BP_ARGS[@]}"}"
while [[ $# -gt 0 ]]; do
  case "$1" in
    --keep)
      [[ $# -ge 2 && "$2" =~ ^[1-9][0-9]*$ ]] || bp_die "--keep 需要正整数"
      KEEP="$2"; shift ;;
    *) bp_die "未知参数: $*" ;;
  esac
  shift
done
bp_find_python

STAMP="$(date +%Y%m%d%H%M%S)"
DEST="${BP_BACKUP_DIR}/${STAMP}"
mkdir -p "${BP_BACKUP_DIR}"
# 目录名精确到秒：同一秒已有备份时直接退出，且必须在挂失败清理钩子之前，
# 否则本次失败会把同名的已有有效备份一并删除
mkdir "${DEST}" 2>/dev/null || bp_die "备份目录已存在（同一秒内重复备份）: ${DEST}，请稍后重试"
# 失败时清掉半成品目录，避免被 restore / drill 误选为"最新备份"
cleanup_on_fail() {
  local rc=$?
  if [[ ${rc} -ne 0 ]]; then
    rm -rf "${DEST}"
    echo "backup FAILED (rc=${rc}); partial output removed" >&2
  fi
}
trap cleanup_on_fail EXIT

backup_local() {
  local db="${ROOT}/data/sqlite/bid.db"
  local files_dir="${ROOT}/data/files"
  [[ -f "${db}" ]] || bp_die "找不到数据库 ${db}（生产 Compose 请加 --compose）"
  # SQLite Online Backup API，避免 WAL 热拷贝不一致
  "${BP_PY}" - "${db}" "${DEST}/bid.db" <<'PY'
import sqlite3
import sys

src = sqlite3.connect(sys.argv[1])
dst = sqlite3.connect(sys.argv[2])
with dst:
    src.backup(dst)
dst.close()
src.close()
PY
  if [[ -d "${files_dir}" ]]; then
    bp_tar_create "${DEST}/files.tgz" "${ROOT}/data" files
  else
    echo "warn: ${files_dir} 不存在，跳过文件包" >&2
  fi
}

backup_compose() {
  bp_require_compose
  if [[ -z "$(bp_compose ps --status running -q "${BP_COMPOSE_SERVICE}" 2>/dev/null)" ]]; then
    bp_die "服务 ${BP_COMPOSE_SERVICE} 未运行（compose 模式经运行中的容器读取命名卷）"
  fi
  local tmp="/tmp/bp-backup-${STAMP}.db"
  # 1) 容器内在线备份到临时文件
  bp_compose_exec python - "${BP_CONTAINER_DATA}/sqlite/bid.db" "${tmp}" <<'PY'
import os
import sqlite3
import sys

src_path, dst_path = sys.argv[1], sys.argv[2]
if not os.path.isfile(src_path):
    raise SystemExit(f"容器内找不到数据库 {src_path}")
src = sqlite3.connect(src_path)
dst = sqlite3.connect(dst_path)
with dst:
    src.backup(dst)
dst.close()
src.close()
PY
  # 2) 拷出并删除容器内临时文件
  if ! bp_compose_exec cat "${tmp}" >"${DEST}/bid.db"; then
    bp_compose_exec rm -f "${tmp}" || true
    bp_die "从容器拷出数据库失败"
  fi
  bp_compose_exec rm -f "${tmp}"
  # 3) 文件包：容器内 tar 到 stdout
  if bp_compose_exec test -d "${BP_CONTAINER_DATA}/files"; then
    bp_compose_exec tar -C "${BP_CONTAINER_DATA}" -czf - files >"${DEST}/files.tgz"
  else
    echo "warn: 容器内 ${BP_CONTAINER_DATA}/files 不存在，跳过文件包" >&2
  fi
}

case "${BP_MODE}" in
  local) backup_local ;;
  compose) backup_compose ;;
  *) bp_die "未知模式 ${BP_MODE}" ;;
esac

# 统一校验：库完整且是业务库；文件包可读
[[ -s "${DEST}/bid.db" ]] || bp_die "备份库为空"
ALEMBIC_VERSION="$(bp_verify_sqlite "${DEST}/bid.db")" || bp_die "备份库校验失败"
FILES_COUNT=0
if [[ -f "${DEST}/files.tgz" ]]; then
  [[ -s "${DEST}/files.tgz" ]] || bp_die "files.tgz 为空"
  FILES_COUNT="$(bp_tar_count "${DEST}/files.tgz")" || bp_die "files.tgz 无法读取"
fi

sha256_of() {
  "${BP_PY}" -c 'import hashlib,sys;print(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest())' "$1"
}

{
  echo "stamp=${STAMP}"
  echo "mode=${BP_MODE}"
  echo "alembic_version=${ALEMBIC_VERSION}"
  echo "db=yes"
  echo "db_sha256=$(sha256_of "${DEST}/bid.db")"
  if [[ -f "${DEST}/files.tgz" ]]; then
    echo "files=yes"
    echo "files_count=${FILES_COUNT}"
    echo "files_sha256=$(sha256_of "${DEST}/files.tgz")"
  else
    echo "files=no"
  fi
} >"${DEST}/MANIFEST.txt"

echo "backup ok -> ${DEST} (alembic=${ALEMBIC_VERSION}, files=${FILES_COUNT})"

# 保留策略：仅在本次备份成功后清理；只认 14 位数字时间戳目录，_drill_* 与其他目录一概不动
if [[ -n "${KEEP}" ]]; then
  idx=0
  while IFS= read -r name; do
    idx=$((idx + 1))
    [[ ${idx} -gt ${KEEP} && "${name}" != "${STAMP}" ]] || continue
    rm -rf "${BP_BACKUP_DIR:?}/${name}"
    echo "pruned old backup ${name}"
  done < <(ls -1 "${BP_BACKUP_DIR}" | grep -E '^[0-9]{14}$' | sort -r)
fi
