"""守卫：domains 内不得直接写正式文件，统一走 core.files 的原子发布 / 流式上传。"""

from __future__ import annotations

from pathlib import Path

DOMAINS = Path(__file__).resolve().parents[1] / "app" / "domains"

FORBIDDEN = (".write_bytes(", ".write_text(", "doc.save(str(")

# 相对 domains 的 posix 路径 -> 豁免理由
ALLOWLIST = {
    # 心跳/探针是运行时状态文件，不属于 FILES_ROOT 正式产物
    "admin/heartbeat.py": "heartbeat 状态文件",
    "api/health.py": "磁盘可写探针",
}


def test_no_direct_formal_file_writes_in_domains() -> None:
    offenders: list[str] = []
    for path in sorted(DOMAINS.rglob("*.py")):
        rel = path.relative_to(DOMAINS).as_posix()
        if rel in ALLOWLIST:
            continue
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            stripped = line.strip()
            if stripped.startswith("#"):
                continue
            for token in FORBIDDEN:
                if token in line:
                    offenders.append(f"{rel}:{lineno}: {token}")
    assert not offenders, "请改用 atomic_publish_* / stage_upload:\n" + "\n".join(offenders)
