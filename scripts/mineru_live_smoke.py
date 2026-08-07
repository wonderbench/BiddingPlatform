#!/usr/bin/env python3
"""MinerU 真机冒烟（单次）：读 apikey/mineru.md，不打印 Token。

用法（仓库根目录）:
  python3 scripts/mineru_live_smoke.py
"""

from __future__ import annotations

import json
import re
import sys
import time
import zipfile
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
API = "http://127.0.0.1:8000/api/v1"
SAMPLE = ROOT / "test" / "2026年黄埭镇道路养护服务.docx"
MINERU_MD = ROOT / "apikey" / "mineru.md"
OUT = ROOT / "data" / "smoke" / "mineru_live_result.json"


def _extract_token(text: str) -> str:
    # 优先取 fenced code 块中的首行非空内容
    blocks = re.findall(r"```(?:\w*)\n(.*?)```", text, flags=re.S)
    for block in blocks:
        for line in block.splitlines():
            line = line.strip()
            if line and not line.startswith("http"):
                return line
    # 回退：Token: 后一行
    m = re.search(r"Token\s*[:：]\s*(\S+)", text)
    if m:
        return m.group(1).strip()
    raise SystemExit("未能从 apikey/mineru.md 解析 Token")


def _envelope(resp: httpx.Response) -> dict:
    try:
        body = resp.json()
    except Exception:
        raise SystemExit(f"非 JSON 响应 HTTP {resp.status_code}: {resp.text[:300]}")
    if resp.status_code >= 400 or body.get("code", 0) != 0:
        raise SystemExit(
            f"API 失败 HTTP {resp.status_code} code={body.get('code')} msg={body.get('message')}"
        )
    return body["data"]


def main() -> None:
    if not SAMPLE.is_file():
        raise SystemExit(f"样例不存在: {SAMPLE}")
    token = _extract_token(MINERU_MD.read_text(encoding="utf-8"))
    print(f"sample={SAMPLE.name} size={SAMPLE.stat().st_size}")
    print(f"mineru_token_len={len(token)} (not printed)")

    result: dict = {"ok": False, "steps": []}

    with httpx.Client(timeout=120.0) as client:
        # 1) login admin1
        login = _envelope(
            client.post(f"{API}/auth/login", json={"username": "admin1", "password": "123456"})
        )
        headers = {"Authorization": f"Bearer {login['access_token']}"}
        result["steps"].append({"login": "ok"})

        # 2) save mineru token + test
        _envelope(
            client.put(
                f"{API}/settings/mineru",
                headers=headers,
                json={"token": token, "model_version": "pipeline"},
            )
        )
        test = _envelope(
            client.post(f"{API}/settings/mineru/test", headers=headers, json={})
        )
        result["steps"].append({"mineru_test": test})
        print(f"mineru_test ok={test.get('ok')} msg={test.get('message')} latency_ms={test.get('latency_ms')}")
        if not test.get("ok"):
            OUT.parent.mkdir(parents=True, exist_ok=True)
            OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
            raise SystemExit("MinerU Token 测连失败，中止")

        # 3) create project
        project = _envelope(
            client.post(
                f"{API}/projects",
                headers=headers,
                json={"title": "MinerU真机冒烟-黄埭镇道路养护", "biz_type": "工程"},
            )
        )
        project_id = project["id"]
        result["project_id"] = project_id
        result["steps"].append({"create_project": project_id})

        # 4) upload original
        with SAMPLE.open("rb") as f:
            uploaded = _envelope(
                client.post(
                    f"{API}/projects/{project_id}/sources",
                    headers=headers,
                    data={"kind": "original"},
                    files={
                        "file": (
                            SAMPLE.name,
                            f,
                            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        )
                    },
                )
            )
        source_id = uploaded["id"]
        result["source_id"] = source_id
        result["steps"].append({"upload": {"id": source_id, "name": uploaded.get("original_name")}})
        print(f"uploaded source_id={source_id}")

        # 5) start parse_mineru
        started = _envelope(
            client.post(
                f"{API}/projects/{project_id}/parse",
                headers=headers,
                json={"mode": "mineru", "source_file_id": source_id},
            )
        )
        job_id = started["job_id"]
        result["job_id"] = job_id
        result["steps"].append({"parse_start": started})
        print(f"job_id={job_id} type={started.get('job_type')}")

        # 6) poll job up to 12 min
        deadline = time.time() + 12 * 60
        final = None
        while time.time() < deadline:
            job = _envelope(client.get(f"{API}/jobs/{job_id}", headers=headers))
            status = job.get("status")
            print(f"job status={status} attempts={job.get('attempts')}")
            if status in ("succeeded", "failed"):
                final = job
                break
            time.sleep(5)

        if final is None:
            result["error"] = "job_timeout"
            OUT.parent.mkdir(parents=True, exist_ok=True)
            OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
            raise SystemExit("Job 超时（12 分钟）")

        result["job"] = {
            "status": final.get("status"),
            "error": final.get("error"),
            "result_keys": list((final.get("result") or {}).keys()),
            "result": final.get("result"),
        }
        if final.get("status") != "succeeded":
            OUT.parent.mkdir(parents=True, exist_ok=True)
            OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
            raise SystemExit(f"Job 失败: {final.get('error')}")

        # 7) fetch parse result
        parse = _envelope(client.get(f"{API}/projects/{project_id}/parse-result", headers=headers))
        md_path = parse.get("markdown_path")
        result["parse_result"] = {
            "markdown_path": md_path,
            "quality": parse.get("quality"),
            "overview_type": type(parse.get("overview")).__name__,
        }
        print(f"markdown_path={md_path}")

        files_root = ROOT / "data" / "files"
        md_abs = files_root / md_path if md_path else None
        md_preview = ""
        md_chars = 0
        if md_abs and md_abs.is_file():
            text = md_abs.read_text(encoding="utf-8", errors="replace")
            md_chars = len(text)
            md_preview = text[:500]
            result["markdown"] = {"chars": md_chars, "preview": md_preview}
            print(f"markdown_chars={md_chars}")
            print("--- preview ---")
            print(md_preview)
            print("--- end preview ---")
        else:
            result["markdown"] = {"chars": 0, "missing": True}
            print("WARNING: markdown file missing on disk")

        result["ok"] = bool(md_chars > 0)
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"wrote {OUT}")
        if not result["ok"]:
            raise SystemExit("冒烟未通过：无有效 Markdown")
        print("SMOKE_PASS")


if __name__ == "__main__":
    main()
