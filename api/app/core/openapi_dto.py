"""将高价值 Public DTO 注入 OpenAPI components.schemas。

路由 handlers 当前多返回 success() 字典且未声明 response_model，
自动导出的 OpenAPI 只有请求体 schema。此处不改路由，仅把 Public
Pydantic 模型提升进 components，供契约快照与前端 orval 类型生成使用。
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel
from pydantic.json_schema import models_json_schema

from app.domains.audit.schemas import (
    AuditFindingPublic,
    AuditProjectPublic,
    AuditReportPublic,
)
from app.domains.auth.schemas import IntegrationTokenCreatePublic, IntegrationTokenPublic, TokenData, UserPublic
from app.domains.chapters.schemas import (
    ChapterBatchPatchPublic,
    ChapterListPublic,
    ChapterPublic,
    ImageKeywordsResponse,
    TerminologyCheckPublic,
    TextTransformResponse,
    WriteAssistResponse,
)
from app.domains.export.schemas import (
    ExportListPublic,
    ExportPrefsPublic,
    ExportPreflightPublic,
    ExportPublic,
    ExportStartResponse,
)
from app.domains.images.schemas import (
    GalleryImagePublic,
    GalleryPublic,
    ImageReferenceListPublic,
    ImageReferencePublic,
)
from app.domains.jobs.schemas import JobPublic
from app.domains.knowledge.schemas import (
    KnowledgeEvidenceListPublic,
    KnowledgeEvidencePublic,
    KnowledgeItemPublic,
    KnowledgeReferenceListPublic,
    KnowledgeReferencePublic,
    OutlineNodeKnowledgePolicy,
    ProjectKnowledgePolicy,
)
from app.domains.outline.schemas import (
    OutlineConfirmResponse,
    OutlineDirectionListPublic,
    OutlineDirectionPublic,
    OutlineNodePublic,
    OutlineTreePublic,
)
from app.domains.parse.schemas import ParseMarkdownPublic, ParseResultPublic
from app.domains.plan.schemas import PlanPublic
from app.domains.projects.schemas import ProjectPublic, WritingManifestPublic
from app.domains.sources.schemas import SourceFilePublic

# 高价值响应 DTO；名称即 OpenAPI schema 名
PUBLIC_DTO_MODELS: tuple[type[BaseModel], ...] = (
    UserPublic,
    TokenData,
    IntegrationTokenPublic,
    IntegrationTokenCreatePublic,
    ProjectPublic,
    WritingManifestPublic,
    ProjectKnowledgePolicy,
    OutlineNodeKnowledgePolicy,
    JobPublic,
    ChapterPublic,
    ChapterListPublic,
    ChapterBatchPatchPublic,
    WriteAssistResponse,
    TextTransformResponse,
    ImageKeywordsResponse,
    TerminologyCheckPublic,
    OutlineNodePublic,
    OutlineTreePublic,
    OutlineConfirmResponse,
    OutlineDirectionPublic,
    OutlineDirectionListPublic,
    ParseResultPublic,
    ParseMarkdownPublic,
    PlanPublic,
    KnowledgeItemPublic,
    KnowledgeEvidencePublic,
    KnowledgeEvidenceListPublic,
    KnowledgeReferencePublic,
    KnowledgeReferenceListPublic,
    GalleryPublic,
    GalleryImagePublic,
    ImageReferencePublic,
    ImageReferenceListPublic,
    AuditProjectPublic,
    AuditFindingPublic,
    AuditReportPublic,
    ExportPublic,
    ExportListPublic,
    ExportPrefsPublic,
    ExportPreflightPublic,
    ExportStartResponse,
    SourceFilePublic,
)


def build_public_dto_schemas() -> dict[str, Any]:
    """生成可并入 components.schemas 的 schema 字典（含嵌套 $defs 展开）。"""
    _, bundled = models_json_schema(
        [(model, "serialization") for model in PUBLIC_DTO_MODELS],
        ref_template="#/components/schemas/{model}",
    )
    defs = bundled.get("$defs") or {}
    if not isinstance(defs, dict):
        return {}
    return dict(defs)


def inject_public_dtos(openapi_schema: dict[str, Any]) -> dict[str, Any]:
    """把 Public DTO 合并进 openapi_schema['components']['schemas']（不覆盖已有同名项）。"""
    components = openapi_schema.setdefault("components", {})
    schemas = components.setdefault("schemas", {})
    for name, schema in build_public_dto_schemas().items():
        schemas.setdefault(name, schema)
    return openapi_schema
