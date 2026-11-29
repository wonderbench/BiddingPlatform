"""G1 离线召回评测 harness：真实入库路径 + 真实策略/检索器，零网络、零 LLM。

入库：KnowledgeService.upload（md/txt 同步分块）、handle_parse_knowledge（docx 真实解析 handler）、
系统预置走 scan_and_register_system_knowledge；检索：与写作路径同一个 _resolve_knowledge_match。
"""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from uuid import uuid4

from sqlalchemy import select

FIXTURE_DIR = Path(__file__).parent / "fixtures"

_ENV_KEYS = ("SQLITE_PATH", "FILES_ROOT", "SCHEMA_REVISION_CHECK", "APP_ENV")


@dataclass
class FragmentFact:
    item_key: str
    owner: str | None
    scope: str
    status: str
    item_exists: bool
    chunk_exists: bool
    body: str


@dataclass
class QueryResult:
    qid: str
    project: str
    project_owner: str
    node: str
    spec: dict
    effective_mode: str
    text: str
    unused_reason: str | None
    hit_keys: list[str]
    fragments: list[FragmentFact]
    excerpt_heads: list[str]


@dataclass
class EvalRun:
    results: list[QueryResult] = field(default_factory=list)
    dangling_refs: int = 0
    item_count: int = 0
    project_count: int = 0


@contextmanager
def _isolated_env(workdir: Path) -> Iterator[None]:
    """临时指向独立 SQLite/文件目录，退出后还原，避免污染其它测试。"""
    from app.core.config import get_settings

    saved = {k: os.environ.get(k) for k in _ENV_KEYS}
    os.environ["SQLITE_PATH"] = str(workdir / "eval.db")
    os.environ["FILES_ROOT"] = str(workdir / "files")
    os.environ["SCHEMA_REVISION_CHECK"] = "false"
    os.environ["APP_ENV"] = "test"
    get_settings.cache_clear()
    try:
        yield
    finally:
        for key, val in saved.items():
            if val is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = val
        get_settings.cache_clear()


def _load_models() -> None:
    import app.domains.admin.models  # noqa: F401
    import app.domains.audit.models  # noqa: F401
    import app.domains.auth.models  # noqa: F401
    import app.domains.chapters.models  # noqa: F401
    import app.domains.enterprise.models  # noqa: F401
    import app.domains.export.models  # noqa: F401
    import app.domains.images.models  # noqa: F401
    import app.domains.jobs.models  # noqa: F401
    import app.domains.knowledge.models  # noqa: F401
    import app.domains.outline.models  # noqa: F401
    import app.domains.parse.models  # noqa: F401
    import app.domains.plan.models  # noqa: F401
    import app.domains.projects.models  # noqa: F401
    import app.domains.settings_ai.models  # noqa: F401
    import app.domains.sources.models  # noqa: F401


def load_corpus() -> dict:
    return json.loads((FIXTURE_DIR / "corpus.json").read_text(encoding="utf-8"))


def _read_doc(name: str) -> str:
    return (FIXTURE_DIR / "docs" / name).read_text(encoding="utf-8")


def _staged(files_root: Path, filename: str, data: bytes):
    """构造与 stage_upload 等价的临时区文件，交给真实 upload 提升。"""
    import hashlib

    from app.core.uploads import StagedUpload

    tmp_dir = files_root / "tmp" / "upload"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    path = tmp_dir / f"{uuid4().hex}{Path(filename).suffix}"
    path.write_bytes(data)
    return StagedUpload(path=path, size=len(data), sha256=hashlib.sha256(data).hexdigest())


def _docx_bytes(text: str) -> bytes:
    import io

    from docx import Document

    doc = Document()
    for line in text.splitlines():
        if line.strip():
            doc.add_paragraph(line)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _seed_items(db, corpus: dict, users: dict[str, object], files_root: Path) -> dict[str, str]:
    """按生产路径入库，返回 key -> item_id。"""
    from app.domains.jobs.fencing import ExecutionClaim
    from app.domains.jobs.models import Job
    from app.domains.knowledge.handlers import handle_parse_knowledge
    from app.domains.knowledge.models import KnowledgeItem
    from app.domains.knowledge.seed import scan_and_register_system_knowledge
    from app.domains.knowledge.service import KnowledgeService

    service = KnowledgeService(db)
    ids: dict[str, str] = {}

    for spec in corpus["items"]:
        if spec.get("system"):
            continue
        raw = _read_doc(spec["file"])
        data = _docx_bytes(raw) if spec.get("format") == "docx" else raw.encode("utf-8")
        owner = users[spec["owner"]]
        public = service.upload(owner.id, spec["upload_name"], _staged(files_root, spec["upload_name"], data))
        ids[spec["key"]] = public.id
        if spec.get("format") == "docx":
            # 真实 parse handler：docx -> parsed md -> chunk 入库；不触发 enrich（无 LLM）
            job = db.scalars(
                select(Job).where(Job.type == "parse_knowledge", Job.payload_json.contains(public.id))
            ).first()
            handle_parse_knowledge(db, job, ExecutionClaim.from_job(job))
            db.commit()

    # 系统预置：落盘到 _system 目录后走真实扫描注册（标题取文内 H1）
    sys_dir = files_root / "knowledge" / "_system"
    sys_dir.mkdir(parents=True, exist_ok=True)
    for spec in corpus["items"]:
        if spec.get("system"):
            (sys_dir / f"{spec['key']}.md").write_text(_read_doc(spec["file"]), encoding="utf-8")
    scan_and_register_system_knowledge(db)
    db.commit()
    for spec in corpus["items"]:
        if spec.get("system"):
            row = db.scalars(
                select(KnowledgeItem).where(KnowledgeItem.path.like(f"%{spec['key']}.md"))
            ).one()
            ids[spec["key"]] = row.id
    return ids


def _seed_projects(db, corpus: dict, users: dict, ids: dict[str, str]):
    from app.domains.knowledge.policy import KnowledgePolicyService
    from app.domains.knowledge.schemas import OutlineNodeKnowledgePolicy, ProjectKnowledgePolicy
    from app.domains.outline.models import OutlineNode
    from app.domains.projects.models import Project

    policy = KnowledgePolicyService(db)
    project_ids: dict[str, str] = {}
    node_ids: dict[tuple[str, str], str] = {}
    for pspec in corpus["projects"]:
        owner = users[pspec["owner"]]
        pid = str(uuid4())
        db.add(Project(id=pid, user_id=owner.id, title=pspec["title"]))
        db.flush()
        project_ids[pspec["key"]] = pid
        for sort, nspec in enumerate(pspec["nodes"]):
            nid = str(uuid4())
            db.add(OutlineNode(id=nid, project_id=pid, title=nspec["title"], level=1, sort=sort))
            node_ids[(pspec["key"], nspec["key"])] = nid
        db.commit()
        policy.put_project_policy(
            owner,
            pid,
            ProjectKnowledgePolicy(
                mode=pspec["mode"], knowledge_ids=[ids[k] for k in pspec.get("selected", [])]
            ),
        )
        for nspec in pspec["nodes"]:
            if nspec.get("mode"):
                policy.put_node_policy(
                    owner,
                    pid,
                    node_ids[(pspec["key"], nspec["key"])],
                    OutlineNodeKnowledgePolicy(
                        mode=nspec["mode"],
                        knowledge_ids=[ids[k] for k in nspec.get("selected", [])],
                    ),
                )
    return project_ids, node_ids


def _apply_final_states(db, corpus: dict, users: dict, ids: dict[str, str]) -> None:
    """策略保存之后让资料失效：重解析中/失败（chunk 残留）与已删除。"""
    from app.domains.knowledge.models import KnowledgeItem
    from app.domains.knowledge.service import KnowledgeService

    for spec in corpus["items"]:
        state = spec.get("final_state")
        if not state:
            continue
        if state == "deleted":
            KnowledgeService(db).delete(users[spec["owner"]].id, ids[spec["key"]])
        else:
            db.get(KnowledgeItem, ids[spec["key"]]).status = state
            db.commit()


def _count_dangling_refs(db) -> int:
    from sqlalchemy import func

    from app.domains.knowledge.models import KnowledgeItem
    from app.domains.outline.models import OutlineNodeKnowledgeRef
    from app.domains.projects.models import ProjectKnowledgeRef

    total = 0
    for model in (ProjectKnowledgeRef, OutlineNodeKnowledgeRef):
        total += db.scalar(
            select(func.count())
            .select_from(model)
            .outerjoin(KnowledgeItem, KnowledgeItem.id == model.knowledge_item_id)
            .where(KnowledgeItem.id.is_(None))
        )
    return int(total)


def _run_queries(db, corpus, users, ids, project_ids, node_ids) -> list[QueryResult]:
    from app.domains.chapters.handlers.knowledge_evidence import _resolve_knowledge_match
    from app.domains.knowledge.models import KnowledgeChunk, KnowledgeItem
    from app.domains.projects.models import Project

    key_by_id = {v: k for k, v in ids.items()}
    user_key_by_id = {u.id: k for k, u in users.items()}
    projects = {p["key"]: p for p in corpus["projects"]}
    results: list[QueryResult] = []

    for q in corpus["queries"]:
        pspec = projects[q["project"]]
        nspec = next(n for n in pspec["nodes"] if n["key"] == q["node"])
        project = db.get(Project, project_ids[q["project"]])
        # 与写作路径一致：节点标题 + 评分点正文
        score_body = nspec["score"]
        match = _resolve_knowledge_match(
            db,
            project=project,
            outline_node_id=node_ids[(q["project"], q["node"])],
            node_title=nspec["title"],
            score_query_text=score_body,
        )
        facts: list[FragmentFact] = []
        for frag in match.fragments:
            item = db.get(KnowledgeItem, frag.knowledge_item_id)
            chunk = db.get(KnowledgeChunk, frag.chunk_id) if frag.chunk_id else None
            facts.append(
                FragmentFact(
                    item_key=key_by_id.get(frag.knowledge_item_id, f"?{frag.knowledge_item_id}"),
                    owner=user_key_by_id.get(item.user_id) if item and item.user_id else None,
                    scope=item.scope if item else "",
                    status=item.status if item else "",
                    item_exists=item is not None,
                    chunk_exists=chunk is not None,
                    body=chunk.body_text if chunk else frag.excerpt_text,
                )
            )
        results.append(
            QueryResult(
                qid=q["id"],
                project=q["project"],
                project_owner=pspec["owner"],
                node=q["node"],
                spec=q,
                effective_mode=match.retrieval_mode or "",
                text=match.text or "",
                unused_reason=match.unused_reason,
                hit_keys=[key_by_id.get(h.id, f"?{h.id}") for h in match.hits],
                fragments=facts,
                excerpt_heads=[f.excerpt_text.strip()[:40] for f in match.fragments],
            )
        )
    return results


def run_eval(workdir: Path | None = None) -> EvalRun:
    """建库 → 入库 → 策略 → 失效 → 逐查询检索；workdir 为空时用临时目录。"""
    own_tmp = None
    if workdir is None:
        own_tmp = tempfile.TemporaryDirectory(prefix="g1_retrieval_", ignore_cleanup_errors=True)
        workdir = Path(own_tmp.name)
    try:
        with _isolated_env(workdir):
            from app.core.db import get_engine, get_session_factory, init_db_engine
            from app.domains.auth.models import User
            from app.domains.knowledge import fts
            from app.models import Base

            _load_models()
            engine = init_db_engine()
            Base.metadata.create_all(bind=engine)
            with engine.connect() as conn:
                fts.ensure_schema(conn)
                conn.commit()
            corpus = load_corpus()
            files_root = workdir / "files"
            with get_session_factory()() as db:
                users = {}
                for name in corpus["users"]:
                    user = User(id=str(uuid4()), username=name, password_hash="!", role="worker")
                    db.add(user)
                    users[name] = user
                db.commit()
                ids = _seed_items(db, corpus, users, files_root)
                project_ids, node_ids = _seed_projects(db, corpus, users, ids)
                _apply_final_states(db, corpus, users, ids)
                run = EvalRun(
                    results=_run_queries(db, corpus, users, ids, project_ids, node_ids),
                    dangling_refs=_count_dangling_refs(db),
                    item_count=len(ids),
                    project_count=len(project_ids),
                )
            get_engine().dispose()
            return run
    finally:
        if own_tmp is not None:
            own_tmp.cleanup()
