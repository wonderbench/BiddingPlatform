#!/usr/bin/env python3
"""从唯一源文件生成 Skill 快照，写入版本号和 SHA-256。

用法：
    python3 scripts/sync_skill_snapshot.py

源文件：docs/投标技术方案正文写作标准.md
快照：  ~/.codex/skills/write-bid-technical-body/references/writing-standard.md
"""

from __future__ import annotations

import hashlib
import re
import sys
from datetime import datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SOURCE = REPO_ROOT / "docs" / "投标技术方案正文写作标准.md"
SKILL_DIR = Path.home() / ".codex" / "skills" / "write-bid-technical-body" / "references"
SNAPSHOT = SKILL_DIR / "writing-standard.md"


def extract_version(text: str) -> str:
    m = re.search(r"本标准\s+v(\d+\.\d+)", text)
    return f"v{m.group(1)}" if m else "unknown"


def main() -> int:
    if not SOURCE.exists():
        print(f"✗ 源文件不存在: {SOURCE}", file=sys.stderr)
        return 1

    source_text = SOURCE.read_text(encoding="utf-8")
    sha256 = hashlib.sha256(source_text.encode("utf-8")).hexdigest()
    version = extract_version(source_text)
    sync_date = datetime.now().strftime("%Y-%m-%d %H:%M")

    header = f"""# 参考快照说明

- 来源：`docs/投标技术方案正文写作标准.md`
- 源文件版本：**{version}**
- 源文件 SHA-256：`{sha256}`
- 同步日期：{sync_date}
- 快照版本：{version}-snapshot
- 使用边界：本文件规定写作方式，不是现行行业规范数据库。文中的公路检测参数、JTG 编号、道路数量和数值均为格式示例，未经项目资料或权威来源核验不得复用为项目事实。
- 维护规则：**禁止手工编辑本文件**。修改写作规则请编辑源文件，然后运行 `python3 scripts/sync_skill_snapshot.py` 重新生成。

---

"""

    SKILL_DIR.mkdir(parents=True, exist_ok=True)
    SNAPSHOT.write_text(header + source_text, encoding="utf-8")

    source_lines = len(source_text.splitlines())
    snapshot_lines = len((header + source_text).splitlines())
    print(f"✓ 快照已同步")
    print(f"  源文件版本: {version}")
    print(f"  源文件行数: {source_lines}")
    print(f"  快照行数:   {snapshot_lines}")
    print(f"  SHA-256:    {sha256[:16]}...")
    print(f"  输出路径:   {SNAPSHOT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
