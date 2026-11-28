#!/bin/sh
# 以 root 启动：修正数据卷属主后降权为 app（uid 10001）运行业务进程。
# - 新卷：镜像内 /data/{sqlite,files} 已归属 app，命名卷首次挂载会继承，这里不做任何事；
# - 旧卷（历史版本以 root 运行写入）：首次启动递归 chown 一次，之后目录属主已正确即跳过；
# - BP_SKIP_DATA_CHOWN=1 可关闭（例如 Linux 开发机绑定挂载 ./data，不希望改宿主机属主）。
set -e

APP_UID=10001

if [ "$(id -u)" = "0" ]; then
  if [ "${BP_SKIP_DATA_CHOWN:-0}" != "1" ]; then
    mkdir -p /data/sqlite /data/files
    for d in /data/sqlite /data/files; do
      if [ "$(stat -c %u "$d")" != "$APP_UID" ]; then
        echo "entrypoint: fixing ownership of $d -> app" >&2
        chown -R app:app "$d"
      fi
    done
  fi
  # setpriv 不改环境变量：HOME 仍是 /root 时 uv 缓存不可写
  export HOME=/home/app
  exec setpriv --reuid=app --regid=app --init-groups "$@"
fi

exec "$@"
