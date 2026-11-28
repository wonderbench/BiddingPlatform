#!/usr/bin/env bash
# 从备份恢复 SQLite 与 files。当前数据不会被删除，而是改名为 *.pre-restore-<时间戳> 保留。
#
# 用法：
#   bash scripts/restore.sh <stamp|备份目录> [--yes]               # local：恢复到宿主机 ./data
#   bash scripts/restore.sh <stamp|备份目录> --compose [--yes]      # 生产：恢复到 Compose 命名卷
#     [--compose-file FILE] [--env-file .env.prod] [--service api] [--backup-dir DIR] [--no-start]
#
# compose 模式会先 stop api/worker，用一次性容器写卷，完成后 up -d（--no-start 则保持停止）。
# local 模式请先自行停止 API 与 Worker。
set -euo pipefail
# shellcheck source=scripts/_backup_common.sh
source "$(dirname "$0")/_backup_common.sh"
bp_parse_common_args "$@"

ASSUME_YES=0
NO_START=0
TARGET=""
for arg in "${BP_ARGS[@]+"${BP_ARGS[@]}"}"; do
  case "${arg}" in
    --yes|-y) ASSUME_YES=1 ;;
    --no-start) NO_START=1 ;;
    -*) bp_die "未知参数: ${arg}" ;;
    *) [[ -z "${TARGET}" ]] || bp_die "只能指定一个备份"; TARGET="${arg}" ;;
  esac
done

if [[ -z "${TARGET}" ]]; then
  echo "usage: $0 <backup-stamp|backup-dir> [--compose] [--yes]" >&2
  echo "available in ${BP_BACKUP_DIR}:" >&2
  ls -1 "${BP_BACKUP_DIR}" 2>/dev/null | grep -v '^_drill_' >&2 || true
  exit 1
fi
if [[ -d "${TARGET}" ]]; then
  SRC="$(cd "${TARGET}" && pwd)"
else
  SRC="${BP_BACKUP_DIR}/${TARGET}"
fi
[[ -d "${SRC}" ]] || bp_die "找不到备份目录: ${SRC}"
[[ -f "${SRC}/bid.db" ]] || bp_die "备份缺少 ${SRC}/bid.db"

bp_find_python
ALEMBIC_VERSION="$(bp_verify_sqlite "${SRC}/bid.db")" || bp_die "拒绝恢复：备份库校验失败"
if [[ -f "${SRC}/files.tgz" ]]; then
  bp_tar_count "${SRC}/files.tgz" >/dev/null || bp_die "拒绝恢复：files.tgz 损坏或含可疑成员"
fi

NOW="$(date +%Y%m%d%H%M%S)"
SUFFIX="pre-restore-${NOW}"
echo "将从 ${SRC} 恢复（mode=${BP_MODE}, alembic=${ALEMBIC_VERSION}）"
echo "当前数据将保留为 *.${SUFFIX}"
if [[ ${ASSUME_YES} -ne 1 ]]; then
  if [[ -t 0 ]]; then
    read -r -p "确认恢复？输入 yes 继续: " answer
    [[ "${answer}" == "yes" ]] || bp_die "已取消"
  else
    bp_die "非交互环境请加 --yes"
  fi
fi

restore_local() {
  local sqlite_dir="${ROOT}/data/sqlite"
  mkdir -p "${sqlite_dir}"
  local f
  for f in bid.db bid.db-wal bid.db-shm; do
    if [[ -f "${sqlite_dir}/${f}" ]]; then
      mv "${sqlite_dir}/${f}" "${sqlite_dir}/${f}.${SUFFIX}"
    fi
  done
  cp -p "${SRC}/bid.db" "${sqlite_dir}/bid.db.restoring"
  mv "${sqlite_dir}/bid.db.restoring" "${sqlite_dir}/bid.db"
  if [[ -f "${SRC}/files.tgz" ]]; then
    if [[ -d "${ROOT}/data/files" ]]; then
      mv "${ROOT}/data/files" "${ROOT}/data/files.${SUFFIX}"
    fi
    bp_tar_extract "${SRC}/files.tgz" "${ROOT}/data"
  fi
}

restore_compose() {
  bp_require_compose
  local d="${BP_CONTAINER_DATA}"
  echo "stopping worker / ${BP_COMPOSE_SERVICE} ..."
  bp_compose stop worker "${BP_COMPOSE_SERVICE}"
  # 数据库：旧库（含 WAL/SHM）改名保留 → 写临时文件 → 原子改名
  bp_compose_run sh -c "set -e; mkdir -p ${d}/sqlite; cd ${d}/sqlite;
    for f in bid.db bid.db-wal bid.db-shm; do if [ -f \$f ]; then mv \$f \$f.${SUFFIX}; fi; done;
    cat > bid.db.restoring; mv bid.db.restoring bid.db" <"${SRC}/bid.db"
  if [[ -f "${SRC}/files.tgz" ]]; then
    bp_compose_run sh -c "set -e; if [ -d ${d}/files ]; then mv ${d}/files ${d}/files.${SUFFIX}; fi;
      tar -C ${d} -xzf -" <"${SRC}/files.tgz"
  fi
  # 卷内复核
  bp_compose_run python -c "import sqlite3,sys;r=sqlite3.connect('${d}/sqlite/bid.db').execute('PRAGMA integrity_check').fetchone();sys.exit(0 if r and r[0]=='ok' else 'restored db integrity_check failed')"
  if [[ ${NO_START} -eq 1 ]]; then
    echo "--no-start：服务保持停止"
  else
    bp_compose up -d
  fi
}

case "${BP_MODE}" in
  local) restore_local ;;
  compose) restore_compose ;;
  *) bp_die "未知模式 ${BP_MODE}" ;;
esac

echo "restored from ${SRC}；旧数据保留为 *.${SUFFIX}，确认无误后可手动删除"
