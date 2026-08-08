#!/usr/bin/env bash
# 将本地草稿 asset/图片库资产 同步到 FILES_ROOT/galleries/_system（不进 git）。
# 用法：
#   FILES_ROOT=./data/files ./scripts/sync_system_gallery_assets.sh
#   ./scripts/sync_system_gallery_assets.sh /path/to/files
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SRC="${ROOT}/asset/图片库资产"
DEST_ROOT="${1:-${FILES_ROOT:-${ROOT}/data/files}}"
DEST="${DEST_ROOT%/}/galleries/_system"

if [[ ! -d "$SRC" && ! -L "$SRC" ]]; then
  echo "源目录不存在: $SRC" >&2
  exit 1
fi

mkdir -p "$DEST"
# 仅同步分类子目录下的图片；跳过 目录.txt / .DS_Store
rsync -a --delete \
  --include='*/' \
  --include='*.png' --include='*.jpg' --include='*.jpeg' --include='*.webp' --include='*.gif' \
  --exclude='*' \
  "$SRC"/ "$DEST"/

echo "已同步到 $DEST"
find -L "$DEST" -type f \( -name '*.png' -o -name '*.jpg' -o -name '*.jpeg' -o -name '*.webp' -o -name '*.gif' \) | wc -l | awk '{print "图片数:", $1}'
