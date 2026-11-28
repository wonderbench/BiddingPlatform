#!/usr/bin/env bash
# backup.sh / restore.sh / restore_drill.sh 共用：参数解析、Python 探测、Compose 调用。
# 仅供 source，不直接执行。

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# --- 运行模式 ---------------------------------------------------------------
# local   ：数据在宿主机 ${ROOT}/data（裸跑 / docker-compose.yml 的 ./data 绑定挂载）
# compose ：数据在 Compose 命名卷（docker-compose.prod.yml 的 bid_data:/data），经容器读写
BP_MODE="${BP_MODE:-local}"
BP_COMPOSE_FILE="${BP_COMPOSE_FILE:-${ROOT}/docker-compose.prod.yml}"
BP_COMPOSE_ENV_FILE="${BP_COMPOSE_ENV_FILE:-}"
BP_COMPOSE_SERVICE="${BP_COMPOSE_SERVICE:-api}"
BP_BACKUP_DIR="${BP_BACKUP_DIR:-${ROOT}/data/backups}"
# 容器内数据根（与 docker-compose.prod.yml 的 SQLITE_PATH / FILES_ROOT 一致）
BP_CONTAINER_DATA="/data"

bp_die() {
  echo "error: $*" >&2
  exit 1
}

# 解析通用参数；未识别参数回填到 BP_ARGS
bp_parse_common_args() {
  BP_ARGS=()
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --compose) BP_MODE="compose" ;;
      --local) BP_MODE="local" ;;
      --compose-file) BP_COMPOSE_FILE="$2"; BP_MODE="compose"; shift ;;
      --env-file) BP_COMPOSE_ENV_FILE="$2"; shift ;;
      --service) BP_COMPOSE_SERVICE="$2"; shift ;;
      --backup-dir) BP_BACKUP_DIR="$2"; shift ;;
      *) BP_ARGS+=("$1") ;;
    esac
    shift
  done
  if [[ "${BP_MODE}" == "compose" && -z "${BP_COMPOSE_ENV_FILE}" && -f "${ROOT}/.env.prod" ]]; then
    BP_COMPOSE_ENV_FILE="${ROOT}/.env.prod"
  fi
}

# 宿主机 Python：优先 $PYTHON，其次能真正运行的 python3 / python（排除 Windows Store 占位程序）
bp_find_python() {
  local cand
  for cand in "${PYTHON:-}" python3 python; do
    [[ -n "${cand}" ]] || continue
    if command -v "${cand}" >/dev/null 2>&1 && "${cand}" -c "import sqlite3" >/dev/null 2>&1; then
      BP_PY="${cand}"
      return 0
    fi
  done
  bp_die "需要宿主机 Python 3（含 sqlite3 模块）；可用 PYTHON=/path/to/python 指定"
}

bp_compose() {
  local args=(compose -f "${BP_COMPOSE_FILE}")
  if [[ -n "${BP_COMPOSE_ENV_FILE}" ]]; then
    args+=(--env-file "${BP_COMPOSE_ENV_FILE}")
  fi
  docker "${args[@]}" "$@"
}

# 在运行中的服务容器里执行命令（stdin/stdout 直通）
bp_compose_exec() {
  bp_compose exec -T "${BP_COMPOSE_SERVICE}" "$@"
}

# 起一次性容器（同卷、不拉依赖），用于服务停止后写卷
bp_compose_run() {
  bp_compose run --rm --no-deps -T "${BP_COMPOSE_SERVICE}" "$@"
}

bp_require_compose() {
  command -v docker >/dev/null 2>&1 || bp_die "compose 模式需要 docker"
  [[ -f "${BP_COMPOSE_FILE}" ]] || bp_die "找不到 Compose 文件: ${BP_COMPOSE_FILE}"
}

# 宿主机侧 tar 一律走 Python tarfile：跨平台（Windows 盘符路径不会被 GNU tar 当成远程主机），
# 读取失败必定非 0，解包用 filter="data" 拒绝绝对路径 / .. 穿越 / 设备文件。
# bp_tar_create <out.tgz> <base_dir> <member>
bp_tar_create() {
  "${BP_PY}" - "$1" "$2" "$3" <<'PY'
import os
import sys
import tarfile

out, base, member = sys.argv[1], sys.argv[2], sys.argv[3]
with tarfile.open(out, "w:gz") as tf:
    tf.add(os.path.join(base, member), arcname=member)
PY
}

# bp_tar_count <file.tgz>：输出普通文件数；包损坏或含可疑成员（绝对路径 / .. / 链接 / 设备）则非 0
bp_tar_count() {
  "${BP_PY}" - "$1" <<'PY'
import posixpath
import sys
import tarfile

with tarfile.open(sys.argv[1], "r:gz") as tf:
    members = tf.getmembers()
for m in members:
    name = m.name.replace("\\", "/")
    if (
        name.startswith("/")
        or ".." in posixpath.normpath(name).split("/")
        or not (m.isfile() or m.isdir())
    ):
        raise SystemExit(f"可疑成员: {m.name}")
print(sum(1 for m in members if m.isfile()))
PY
}

# bp_tar_extract <file.tgz> <dest_dir>
bp_tar_extract() {
  "${BP_PY}" - "$1" "$2" <<'PY'
import os
import sys
import tarfile

with tarfile.open(sys.argv[1], "r:gz") as tf:
    if hasattr(tarfile, "data_filter"):
        tf.extractall(sys.argv[2], filter="data")
    else:  # Python < 3.8.17 / 3.9.17 / 3.10.12 / 3.11.4：手动拒绝危险成员
        dest = os.path.realpath(sys.argv[2])
        for m in tf.getmembers():
            target = os.path.realpath(os.path.join(dest, m.name))
            if not (m.isfile() or m.isdir()) or os.path.commonpath([dest, target]) != dest:
                raise SystemExit(f"拒绝解包可疑成员: {m.name}")
        tf.extractall(dest)
PY
}

# 校验 SQLite 备份文件：integrity_check=ok 且含 alembic_version；输出 alembic 版本
bp_verify_sqlite() {
  "${BP_PY}" - "$1" <<'PY'
import os
import sqlite3
import sys

path = sys.argv[1]
if not os.path.isfile(path):
    raise SystemExit(f"文件不存在: {path}")
conn = sqlite3.connect(path)
try:
    row = conn.execute("PRAGMA integrity_check").fetchone()
    if not row or row[0] != "ok":
        raise SystemExit(f"integrity_check failed: {row}")
    try:
        ver = conn.execute("SELECT version_num FROM alembic_version").fetchone()
    except sqlite3.OperationalError:
        raise SystemExit("alembic_version 表缺失：不是有效的业务库")
    if not ver or not ver[0]:
        raise SystemExit("alembic_version 为空")
    print(ver[0])
finally:
    conn.close()
PY
}
