#!/usr/bin/env bash
# 备份本地 SQLite 与关键文件目录（不含密钥）。
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STAMP="$(date +%Y%m%d%H%M%S)"
DEST="${ROOT}/data/backups/${STAMP}"
mkdir -p "${DEST}"
if [[ -f "${ROOT}/data/sqlite/bid.db" ]]; then
  cp -p "${ROOT}/data/sqlite/bid.db" "${DEST}/bid.db"
fi
if [[ -d "${ROOT}/data/files" ]]; then
  # 仅打包结构示意体积可控时全量；大文件环境可改为 rsync
  # knowledge/_system 系统知识种子目录亦包含在 files.tgz 内（不入库 git）
  tar -C "${ROOT}/data" -czf "${DEST}/files.tgz" files 2>/dev/null || true
fi
echo "backup written to ${DEST}"
