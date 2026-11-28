FROM python:3.12-slim

RUN pip install --no-cache-dir --retries 5 --timeout 60 uv==0.12.5

# 业务进程以非 root 用户 app（uid 10001）运行：入口脚本以 root 启动，修正数据卷属主后用 setpriv 降权。
# /data/{sqlite,files} 在镜像内预建并归属 app，新命名卷首次挂载即继承；旧 root 属主卷由入口脚本一次性修正。
RUN useradd --uid 10001 --create-home --shell /usr/sbin/nologin app     && mkdir -p /app /data/sqlite /data/files     && chown -R app:app /app /data     && command -v setpriv >/dev/null

COPY --chmod=755 docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh

WORKDIR /app
# 构建期依赖安装以 app 身份进行，保证 .venv 与 uv 缓存归属 app
USER app

COPY --chown=app:app pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project

COPY --chown=app:app app ./app
COPY --chown=app:app alembic.ini ./
COPY --chown=app:app alembic ./alembic

RUN uv sync --frozen --no-dev

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1

# 运行期回到 root，由入口脚本降权（docker compose exec 默认也是 root，便于运维与备份）
USER root
ENTRYPOINT ["/usr/local/bin/docker-entrypoint.sh"]

HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD python -c "from urllib.request import urlopen; urlopen('http://127.0.0.1:8000/api/v1/health', timeout=3)"

CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
