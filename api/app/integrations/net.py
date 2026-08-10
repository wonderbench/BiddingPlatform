"""出站 HTTP 公共诊断：连接错误文案。

背景：Worker/API 若从带 HTTP(S)_PROXY 环境变量的 shell 启动，而代理进程已退出，
httpx 会因连不上本地代理端口瞬间抛 ConnectError，笼统的「网络错误」难以定位。
所有出站适配器统一 trust_env=False（不隐式继承 shell 代理），并在 ConnectError
且代理环境变量仍存在时给出明确提示。
"""

from __future__ import annotations

import os

import httpx


def describe_connect_error(exc: httpx.HTTPError) -> str:
    """生成网络错误短语（不含业务前缀），供各适配器拼接。"""
    name = type(exc).__name__
    if isinstance(exc, httpx.ConnectError):
        proxy = (
            os.environ.get("HTTPS_PROXY")
            or os.environ.get("https_proxy")
            or os.environ.get("HTTP_PROXY")
            or os.environ.get("http_proxy")
            or ""
        ).strip()
        if proxy:
            return f"{name}：疑似代理 {proxy} 不可达（进程配置了代理环境变量，但代理无法连接）"
    return name
