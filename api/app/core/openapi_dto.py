"""将高价值 Public DTO 注入 OpenAPI components.schemas。

主路径 JSON 端点已绑定 response_model=ApiResponse[T]；此处继续注入
未被路由直接引用的 Public 模型，避免契约快照漏 schema。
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
    ChapterQcPublic,
    ImageKeywordsResponse,
    ProposalImportPublic,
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
    DiagramProjectDetail,
    DiagramProjectListItem,
    DiagramProjectListPublic,
    DiagramPublishResult,
    DiagramSourceSaveResult,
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
from app.domains.projects.schemas import (
    ProjectFactListPublic,
    ProjectFactPublic,
    ProjectPublic,
    WritingManifestPublic,
)
from app.domains.sources.schemas import SourceFilePublic

# 高价值响应 DTO；名称即 OpenAPI schema 名
PUBLIC_DTO_MODELS: tuple[type[BaseModel], ...] = (
    UserPublic,
    TokenData,
    IntegrationTokenPublic,
    IntegrationTokenCreatePublic,
    ProjectPublic,
    WritingManifestPublic,
    ProjectFactPublic,
    ProjectFactListPublic,
    ProjectKnowledgePolicy,
    OutlineNodeKnowledgePolicy,
    JobPublic,
    ChapterPublic,
    ChapterListPublic,
    ChapterBatchPatchPublic,
    ChapterQcPublic,
    ProposalImportPublic,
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
    DiagramProjectListItem,
    DiagramProjectListPublic,
    DiagramProjectDetail,
    DiagramSourceSaveResult,
    DiagramPublishResult,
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
