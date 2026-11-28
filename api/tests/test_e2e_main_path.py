"""S2-1 主链端到端回归：上传 MD → 解析 → 规划 → 目录 → 撰写 → 导出 DOCX。

全程离线、确定性：
- LLM：用 :class:`FakeLlm` 替换 ``openai_compat.chat`` / ``chat_stream``，按 prompt 类型返回响应；
- Job：经真实 HTTP 入队，再由真实 ``process_one``（DB 租约认领 + 真实 handler）同步执行；
- 不触达 MinerU / DeepSeek / Kimi。
"""

from __future__ import annotations

import json
import re
from collections.abc import Generator
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path
from typing import Any

import pytest
from docx import Document
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.core.db import get_db
from app.domains.auth.enums import UserRole
from app.domains.jobs.models import Job
from app.integrations.llm import openai_compat
from app.integrations.llm.base import LlmError, LlmResult, LlmUsage
from app.main import app
from app.models import Base
from app.worker import process_one
from tests.auth_helpers import create_user, login_token
from tests.fixtures.samples import huangdai_md

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
_PASSWORD = "Passw0rd1"

# 固定目录骨架（一级章标题）；目录条数不足预算下限时由 FakeLlm 在各章补二级节
OUTLINE_L1 = ["第一章 项目理解与服务方案", "第二章 质量与安全保障", "第三章 组织与进度计划"]
# 带三级叶的二级节：{二级标题: 三级标题们}
OUTLINE_L3 = {"第二节 实施路线": ["一、巡查机制", "二、维修流程"]}
# 正文含 Markdown 表格的叶子标题
TABLE_LEAF_TITLE = "项目团队配置"

TABLE_MD = (
    "下表列示主要岗位配置。\n\n"
    "| 岗位 | 人数 | 职责 |\n"
    "| --- | --- | --- |\n"
    "| 项目经理 | 1 | 统筹管理 |\n"
    "| 养护工 | 8 | 日常养护 |\n"
)


@dataclass
class FakeLlm:
    """确定性假 LLM：覆盖解析（事实/概况/评分/技术标目录）、规划、目录树、章节正文。

    未识别的 prompt 抛 LlmError 并记入 ``unknown``，由用例断言为空，避免静默漏测。
    """

    calls: dict[str, int] = field(default_factory=dict)
    unknown: list[str] = field(default_factory=list)

    @staticmethod
    def _blob(messages: object) -> str:
        return "\n".join(str(getattr(m, "content", "") or "") for m in (messages or []))  # type: ignore[attr-defined]

    @staticmethod
    def _kind(blob: str) -> str:
        table = (
            ("你是招标文件事实抽取助手", "parse_facts"),
            ("你是项目概况撰写助手", "parse_summary"),
            ("你是招投标评分与否决条款结构化助手", "parse_scores"),
            ("技术标编制目录要求", "parse_tech_dir"),
            ("你是投标技术方案规划顾问", "plan"),
            ("你是投标技术文件目录策划助手", "outline_tree"),
            ("你是投标技术文件正文撰写专家", "chapter"),
        )
        for needle, kind in table:
            if needle in blob:
                return kind
        return "unknown"

    @staticmethod
    def _pad(seed: str, n: int) -> str:
        unit = seed + "结合招文范围、期限与评分要点展开实施安排。"
        out = seed
        while len(out) < n:
            out += unit
        return out[:n]

    def _plan(self) -> str:
        secs = [
            ("overall", "一、项目总体认知与响应", 700),
            ("path", "二、总体实施或服务路径", 600),
            ("org", "三、组织与职责", 500),
        ]
        return json.dumps(
            {
                "sections": [
                    {"key": k, "title": t, "body": self._pad(f"{t}说明。", n), "target_chars": n}
                    for k, t, n in secs
                ]
            },
            ensure_ascii=False,
        )

    def _outline_tree(self, blob: str) -> str:
        m = re.search(r"节点预算：(\d+)[–-](\d+)", blob)
        node_min = int(m.group(1)) if m else 64
        nodes: list[dict[str, Any]] = []
        for i, l1 in enumerate(OUTLINE_L1):
            nodes.append(
                {"node_key": f"c{i}", "parent_key": None, "title": l1, "level": 1, "score_refs": []}
            )
        # 每章固定 2 个二级节，再按预算下限在各章均匀补足
        pending: list[tuple[str, str, int]] = []
        for i in range(len(OUTLINE_L1)):
            pending.append((f"c{i}", "第一节 工作范围与目标" if i == 0 else "第一节 控制措施", i))
            pending.append((f"c{i}", "第二节 实施路线" if i == 0 else "第二节 " + (TABLE_LEAF_TITLE if i == 2 else "检查与整改"), i))
        # 先序：同一章的二级节须紧随其章；这里按章分组输出
        out: list[dict[str, Any]] = []
        extra_needed = max(0, node_min - len(OUTLINE_L1) - len(pending) - sum(len(v) for v in OUTLINE_L3.values()))
        per_chapter_extra = [extra_needed // 3 + (1 if k < extra_needed % 3 else 0) for k in range(3)]
        for i, l1 in enumerate(OUTLINE_L1):
            out.append(nodes[i])
            seq = 0
            for parent, title, ci in pending:
                if ci != i:
                    continue
                seq += 1
                key = f"c{i}s{seq}"
                out.append({"node_key": key, "parent_key": parent, "title": title, "level": 2, "score_refs": []})
                for j, l3 in enumerate(OUTLINE_L3.get(title.split(" ", 1)[-1] and title, [])):
                    out.append(
                        {"node_key": f"{key}t{j}", "parent_key": key, "title": l3, "level": 3, "score_refs": []}
                    )
            for k in range(per_chapter_extra[i]):
                out.append(
                    {
                        "node_key": f"c{i}x{k}",
                        "parent_key": f"c{i}",
                        "title": f"第{k + 3}节 专项措施{i + 1}-{k + 1}",
                        "level": 2,
                        "score_refs": [],
                    }
                )
        return json.dumps({"nodes": out}, ensure_ascii=False)

    def _chapter(self, blob: str) -> str:
        m = re.search(r'name="chapter_title">>>\n[^\n]*\n(.+?)\n<<<END', blob)
        title = (m.group(1).strip() if m else "本章")
        body = (
            f"针对本项目特点，{title}拟按“要求—措施—责任—记录”闭环实施，"
            "明确检查频次、责任岗位与整改时限，并留存过程记录备查。\n\n"
            "巡查发现问题后由现场负责人当日登记、限期整改，复核合格方可销项。"
        )
        if TABLE_LEAF_TITLE in title:
            body += "\n\n" + TABLE_MD
        return body

    def respond(self, **kwargs: object) -> LlmResult:
        blob = self._blob(kwargs.get("messages"))
        kind = self._kind(blob)
        self.calls[kind] = self.calls.get(kind, 0) + 1
        if kind == "parse_facts":
            content = json.dumps(
                {"facts": {"project_name": "黄埭镇道路养护", "location": "黄埭镇", "duration": "12个月", "scope": "道路养护"}, "missing_fields": []},
                ensure_ascii=False,
            )
        elif kind == "parse_summary":
            content = json.dumps(
                {"summary_md": "# 项目概况\n\n## 一、基本信息\n\n项目为黄埭镇道路养护服务，服务期12个月，范围覆盖道路沿线安全设施维修与日常养护。"},
                ensure_ascii=False,
            )
        elif kind == "parse_scores":
            content = json.dumps(
                {
                    "scores": [
                        {"section": "技术部分", "name": "了解程度", "points": 6, "detail": "得6分。得4分。得2分。", "confidence": 0.9, "evidence": "得6分。得4分。得2分。"}
                    ],
                    "veto": [],
                },
                ensure_ascii=False,
            )
        elif kind == "parse_tech_dir":
            content = json.dumps({"tech_dir": []})
        elif kind == "plan":
            content = self._plan()
        elif kind == "outline_tree":
            content = self._outline_tree(blob)
        elif kind == "chapter":
            content = self._chapter(blob)
        else:
            self.unknown.append(blob[:300])
            raise LlmError("e2e fake: 未识别的 prompt")
        on_delta = kwargs.get("on_delta")
        if callable(on_delta):
            on_delta(content)
        return LlmResult(content=content, usage=LlmUsage(prompt_tokens=10, completion_tokens=20, total_tokens=30))


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[TestClient, None, None]:
    files_root = tmp_path / "files"
    files_root.mkdir()
    monkeypatch.setenv("FILES_ROOT", str(files_root))
    get_settings.cache_clear()
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def _override_db() -> Generator[Session, None, None]:
        session = factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = _override_db
    with TestClient(app) as c:
        c.sync_session_factory = factory  # type: ignore[attr-defined]
        yield c
    app.dependency_overrides.clear()
    get_settings.cache_clear()


@pytest.fixture()
def fake_llm(monkeypatch: pytest.MonkeyPatch) -> FakeLlm:
    fake = FakeLlm()
    monkeypatch.setattr(openai_compat, "chat", fake.respond)
    monkeypatch.setattr(openai_compat, "chat_stream", fake.respond)
    return fake


def flatten_outline(nodes: list[dict]) -> list[dict]:
    """公开目录树为嵌套结构；按文档先序拍平。"""
    out: list[dict] = []
    for n in sorted(nodes, key=lambda x: x["sort"]):
        out.append(n)
        out.extend(flatten_outline(n.get("children") or []))
    return out


class MainPath:
    """按产品步骤驱动真实 HTTP API + 真实 Job handler。"""

    def __init__(self, client: TestClient) -> None:
        self.c = client
        factory = client.sync_session_factory  # type: ignore[attr-defined]
        self._factory = factory
        db = factory()
        try:
            create_user(db, "e2e_worker", UserRole.WORKER.value, password=_PASSWORD)
            create_user(db, "e2e_admin", UserRole.ADMIN.value, password=_PASSWORD)
        finally:
            db.close()
        self.h = {"Authorization": f"Bearer {login_token(client, 'e2e_worker', _PASSWORD)}"}
        self.ah = {"Authorization": f"Bearer {login_token(client, 'e2e_admin', _PASSWORD)}"}
        self.project_id = ""
        self.job_ids: list[str] = []

    # --- helpers -------------------------------------------------------
    def _ok(self, resp: Any) -> Any:
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["code"] == 0, body
        return body["data"]

    def step(self) -> str:
        return self._ok(self.c.get(f"/api/v1/projects/{self.project_id}", headers=self.h))["current_step"]

    def run_jobs(self) -> None:
        """同步消费队列直至为空；任何 Job 非 succeeded 即失败。"""
        db = self._factory()
        try:
            guard = 0
            while process_one(db, "e2e-worker"):
                guard += 1
                assert guard < 50, "Job 队列未收敛"
            db.expire_all()
            for job in db.query(Job).all():
                assert job.status == "succeeded", (job.type, job.status, job.last_error if hasattr(job, "last_error") else "")
        finally:
            db.close()

    def job_status(self, job_id: str) -> dict:
        return self._ok(self.c.get(f"/api/v1/jobs/{job_id}", headers=self.h))

    # --- steps ---------------------------------------------------------
    def configure_models(self) -> None:
        prov = self._ok(
            self.c.post(
                "/api/v1/settings/providers",
                headers=self.ah,
                json={"name": "DeepSeek", "protocol": "openai", "base_url": "https://api.deepseek.com", "api_key": "sk-test-key"},
            )
        )["id"]
        mid = self._ok(
            self.c.post(
                f"/api/v1/settings/providers/{prov}/models",
                headers=self.ah,
                json={"model_id": "deepseek-v4-flash", "display_name": "Flash"},
            )
        )["id"]
        self._ok(
            self.c.put(
                "/api/v1/settings/defaults",
                headers=self.h,
                json={"plan_model": f"{prov}:{mid}", "write_model": f"{prov}:{mid}"},
            )
        )

    def create_project(self) -> None:
        data = self._ok(
            self.c.post("/api/v1/projects", headers=self.h, json={"title": "黄埭镇道路养护投标", "biz_type": "道路工程"})
        )
        self.project_id = data["id"]
        assert data["current_step"] == "extract"

    def upload_and_parse(self) -> None:
        pid = self.project_id
        src = self._ok(
            self.c.post(
                f"/api/v1/projects/{pid}/sources",
                headers=self.h,
                data={"kind": "md"},
                files={"file": ("tender.md", huangdai_md().encode("utf-8"), "text/markdown")},
            )
        )
        started = self._ok(
            self.c.post(f"/api/v1/projects/{pid}/parse", headers=self.h, json={"mode": "markdown", "source_file_id": src["id"]})
        )
        assert started["job_type"] == "parse_markdown"
        self.run_jobs()
        job = self.job_status(started["job_id"])
        assert job["status"] == "succeeded"
        assert self.step() == "extract"
        parsed = self._ok(self.c.get(f"/api/v1/projects/{pid}/parse-result", headers=self.h))
        assert parsed["overview"]["title"]

    def confirm_parse(self) -> None:
        pid = self.project_id
        body: dict[str, bool] = {}
        for _ in range(3):  # 按门禁返回的 required_acknowledgements 逐项补确认
            resp = self.c.post(f"/api/v1/projects/{pid}/parse-result/confirm", headers=self.h, json=body)
            if resp.status_code == 200:
                break
            assert resp.status_code == 400, resp.text
            for need in resp.json()["data"]["required_acknowledgements"]:
                body[f"acknowledge_{need}"] = True
        else:
            pytest.fail("解析确认门禁未收敛")
        assert self.step() == "plan"

    def generate_and_confirm_plan(self) -> None:
        pid = self.project_id
        started = self._ok(self.c.post(f"/api/v1/projects/{pid}/plan/generate", headers=self.h, json={}))
        self.run_jobs()
        assert self.job_status(started["job_id"])["status"] == "succeeded"
        plan = self._ok(self.c.get(f"/api/v1/projects/{pid}/plan", headers=self.h))
        assert "总体认知" in plan["content_md"]
        saved = self._ok(
            self.c.put(
                f"/api/v1/projects/{pid}/plan",
                headers=self.h,
                json={"content_md": plan["content_md"] + "\n\n人工补充：重点关注汛期巡查。", "expected_revision": plan["revision"]},
            )
        )
        assert "汛期巡查" in saved["content_md"]
        confirmed = self._ok(
            self.c.post(f"/api/v1/projects/{pid}/plan/confirm", headers=self.h, json={"acknowledge_plan_override": True})
        )
        assert confirmed["confirmed"] is True
        assert self.step() == "outline"

    def generate_and_confirm_outline(self) -> list[dict]:
        pid = self.project_id
        started = self._ok(self.c.post(f"/api/v1/projects/{pid}/outline/generate", headers=self.h, json={}))
        self.run_jobs()
        assert self.job_status(started["job_id"])["status"] == "succeeded"
        tree = self._ok(self.c.get(f"/api/v1/projects/{pid}/outline", headers=self.h))
        assert tree["nodes"]
        confirmed = self._ok(
            self.c.post(
                f"/api/v1/projects/{pid}/outline/confirm",
                headers=self.h,
                json={"word_length_mode": "fixed", "segment_word_count": 600},
            )
        )
        assert confirmed["confirmed"] is True
        assert self.step() == "write"
        return flatten_outline(self._ok(self.c.get(f"/api/v1/projects/{pid}/outline", headers=self.h))["nodes"])

    def write_all_chapters(self) -> list[dict]:
        pid = self.project_id
        started = self._ok(self.c.post(f"/api/v1/projects/{pid}/chapters/write", headers=self.h, json={}))
        self.run_jobs()
        assert self.job_status(started["job_id"])["status"] == "succeeded"
        chapters = self._ok(self.c.get(f"/api/v1/projects/{pid}/chapters", headers=self.h))["chapters"]
        self._ok(self.c.post(f"/api/v1/projects/{pid}/write/confirm", headers=self.h))
        assert self.step() == "export"
        return chapters

    def export(self, options: dict | None = None) -> list[bytes]:
        """导出并下载；返回每个 DOCX 的字节（分册时多本）。"""
        pid = self.project_id
        body = {"options": options} if options else {}
        started = self._ok(self.c.post(f"/api/v1/projects/{pid}/export", headers=self.h, json=body))
        self.run_jobs()
        assert self.job_status(started["job_id"])["status"] == "succeeded"
        files: list[bytes] = []
        for export_id in started.get("export_ids") or [started["export_id"]]:
            meta = self._ok(self.c.get(f"/api/v1/exports/{export_id}", headers=self.h))
            assert meta["status"] == "succeeded" and meta["download_ready"] is True
            dl = self.c.get(f"/api/v1/exports/{export_id}/download", headers=self.h)
            assert dl.status_code == 200
            assert dl.headers["content-type"] == DOCX_MIME
            files.append(dl.content)
        return files


def drive_until_write(client: TestClient) -> MainPath:
    """跑到「正文已全部生成并确认」，供结构断言复用。"""
    flow = MainPath(client)
    flow.configure_models()
    flow.create_project()
    flow.upload_and_parse()
    flow.confirm_parse()
    flow.generate_and_confirm_plan()
    flow.nodes = flow.generate_and_confirm_outline()  # type: ignore[attr-defined]
    flow.chapters = flow.write_all_chapters()  # type: ignore[attr-defined]
    return flow


def test_main_path_end_to_end(client: TestClient, fake_llm: FakeLlm) -> None:
    flow = drive_until_write(client)
    nodes: list[dict] = flow.nodes  # type: ignore[attr-defined]
    chapters: list[dict] = flow.chapters  # type: ignore[attr-defined]

    # 每个叶子都有章节记录且正文非空
    parent_ids = {n["parent_id"] for n in nodes if n.get("parent_id")}
    leaf_ids = {n["id"] for n in nodes if n["id"] not in parent_ids}
    by_node = {c["outline_node_id"]: c for c in chapters}
    assert leaf_ids and leaf_ids <= set(by_node)
    for nid in leaf_ids:
        assert (by_node[nid]["content_md"] or "").strip(), nid
    assert all(c["status"] in ("draft", "done") for c in chapters if c["outline_node_id"] in leaf_ids)

    files = flow.export()
    assert len(files) == 1
    doc = Document(BytesIO(files[0]))
    assert any("拟按" in p.text for p in doc.paragraphs)

    # fake 覆盖了所有被调用的 prompt 类型，且无未识别请求
    assert fake_llm.unknown == []
    assert {"plan", "outline_tree", "chapter"} <= set(fake_llm.calls)
    assert fake_llm.calls["chapter"] == len(leaf_ids)
