"""项目用例。"""

import json
import logging
import shutil
from pathlib import Path
from uuid import uuid4

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.domains.auth.enums import UserRole
from app.domains.auth.errors import ViewerWriteForbiddenError
from app.domains.auth.models import User
from app.domains.admin.logging import record_activity
from app.domains.projects.access import assert_project_access
from app.domains.projects.errors import ProjectDeleteForbiddenError, ProjectIndustryLockedError
from app.domains.projects.models import Project
from app.domains.projects.repository import ProjectRepository
from app.domains.projects.enums import EngineeringIndustry, ProjectStep, step_rank
from app.domains.projects.schemas import (
    ProjectCreateRequest,
    ProjectPublic,
    ProjectUpdateRequest,
    WritingChapterManifestItem,
    WritingManifestItem,
    WritingManifestPublic,
)

logger = logging.getLogger(__name__)

_INDUSTRY_FIELDS = frozenset({"biz_type", "biz_subtype", "biz_detail"})


def _loads_knowledge_ids(raw: str | None) -> list[str]:
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return []
    if not isinstance(data, list):
        return []
    return [str(x) for x in data if str(x).strip()]


def _enum_value(value: object | None) -> str | None:
    if value is None:
        return None
    return value.value if hasattr(value, "value") else str(value)


class ProjectService:
    def __init__(self, db: Session) -> None:
        self._db = db
        self._projects = ProjectRepository(db)

    def list_projects(self, user: User) -> list[ProjectPublic]:
        if user.role in (UserRole.ADMIN.value, UserRole.VIEWER.value):
            rows = self._projects.list_all()
        else:
            rows = self._projects.list_by_user(user.id)
        return [self._to_public(p) for p in rows]

    def create_project(self, user: User, payload: ProjectCreateRequest) -> ProjectPublic:
        if user.role == UserRole.VIEWER.value:
            raise ViewerWriteForbiddenError()
        project = Project(
            id=str(uuid4()),
            user_id=user.id,
            title=payload.title.strip(),
            biz_type=payload.biz_type.value,
            biz_subtype=_enum_value(payload.biz_subtype),
            biz_detail=(payload.biz_detail.strip() if payload.biz_detail else None),
            appellation=payload.appellation,
            # 写标入口第一步；步骤推进只走域内确认用例
            current_step=ProjectStep.EXTRACT.value,
            parse_status=None,
            knowledge_mode="auto",
            knowledge_ids_json=None,
        )
        self._projects.add(project)
        self._db.flush()
        # 旧 knowledge_ids 字段映射进策略表
        from app.domains.knowledge.policy import KnowledgePolicyService

        KnowledgePolicyService(self._db).apply_project_knowledge_ids_compat(
            project,
            payload.knowledge_ids,
            selected_by=user.id,
        )
        self._db.commit()
        self._db.refresh(project)
        record_activity(
            self._db,
            actor_user_id=user.id,
            actor_username=user.username,
            action="project.create",
            resource_type="project",
            resource_id=project.id,
            project_id=project.id,
            summary=f"创建项目「{project.title}」",
        )
        self._db.commit()
        return self._to_public(project)

    def get_project(self, user: User, project_id: str) -> ProjectPublic:
        project = assert_project_access(self._db, user, project_id, write=False)
        return self._to_public(project)

    def get_writing_manifest(self, user: User, project_id: str) -> WritingManifestPublic:
        """返回受项目权限保护的版本索引，供网页和外部客户端先判定读写门禁。"""
        project = assert_project_access(self._db, user, project_id, write=False)
        from app.domains.chapters.models import Chapter
        from app.domains.outline.repository import OutlineRepository
        from app.domains.parse.models import ParseResult
        from app.domains.plan.models import WritingPlan

        parse = self._db.get(ParseResult, project_id)
        plan = self._db.get(WritingPlan, project_id)
        chapters = (
            self._db.query(Chapter)
            .filter(Chapter.project_id == project_id)
            .order_by(Chapter.updated_at.asc(), Chapter.id.asc())
            .all()
        )
        outline_exists = bool(OutlineRepository(self._db).list_flat(project_id))
        actions = ["project:read", "parse:read", "outline:read", "chapter:read"]
        if user.role != UserRole.VIEWER.value:
            actions.extend(["parse:write", "plan:write", "outline:write", "chapter:write"])
        return WritingManifestPublic(
            project_id=project_id,
            current_step=project.current_step,
            parse_status=project.parse_status,
            parse=(
                WritingManifestItem(
                    id=project_id,
                    revision=int(getattr(parse, "revision", 1) or 1),
                    updated_at=parse.updated_at,
                    status=project.parse_status,
                )
                if parse is not None
                else None
            ),
            plan=(
                WritingManifestItem(
                    id=project_id,
                    revision=int(getattr(plan, "revision", 1) or 1),
                    updated_at=plan.updated_at,
                    status="confirmed" if plan.confirmed else "draft",
                )
                if plan is not None
                else None
            ),
            outline=WritingManifestItem(
                id=project_id,
                revision=int(getattr(project, "outline_revision", 1) or 1),
                updated_at=project.updated_at,
                status="present" if outline_exists else "empty",
            ),
            chapters=[
                WritingChapterManifestItem(
                    id=chapter.id,
                    outline_node_id=chapter.outline_node_id,
                    title=chapter.title,
                    revision=int(chapter.version or 1),
                    updated_at=chapter.updated_at,
                    status=chapter.status,
                )
                for chapter in chapters
            ],
            available_actions=actions,
        )

    def update_project(
        self,
        user: User,
        project_id: str,
        payload: ProjectUpdateRequest,
    ) -> ProjectPublic:
        project = assert_project_access(self._db, user, project_id, write=True)
        data = payload.model_dump(exclude_unset=True)
        if _INDUSTRY_FIELDS & data.keys():
            self._assert_industry_unlocked(project, data)
            self._apply_industry_fields(project, data)
        if "title" in data and data["title"] is not None:
            project.title = data["title"].strip()
        if "appellation" in data:
            project.appellation = data["appellation"]
        if "knowledge_ids" in data:
            from app.domains.knowledge.policy import KnowledgePolicyService

            KnowledgePolicyService(self._db).apply_project_knowledge_ids_compat(
                project,
                data["knowledge_ids"],
                selected_by=user.id,
            )
        self._db.commit()
        self._db.refresh(project)
        record_activity(
            self._db,
            actor_user_id=user.id,
            actor_username=user.username,
            action="project.update",
            resource_type="project",
            resource_id=project.id,
            project_id=project.id,
            summary=f"更新项目「{project.title}」",
        )
        self._db.commit()
        return self._to_public(project)

    def delete_project(self, user: User, project_id: str) -> None:
        if user.role != UserRole.ADMIN.value:
            raise ProjectDeleteForbiddenError()
        project = assert_project_access(self._db, user, project_id, write=False)
        title = project.title
        self._projects.delete(project)
        self._db.commit()
        record_activity(
            self._db,
            actor_user_id=user.id,
            actor_username=user.username,
            action="project.delete",
            resource_type="project",
            resource_id=project_id,
            project_id=project_id,
            summary=f"删除项目「{title}」",
        )
        self._db.commit()
        self._cleanup_project_files(project_id)

    @staticmethod
    def _assert_industry_unlocked(project: Project, data: dict) -> None:
        """规划及之后禁止经通用 PATCH 改行业字段。"""
        if step_rank(project.current_step) < step_rank(ProjectStep.PLAN.value):
            return
        next_type = data["biz_type"] if "biz_type" in data else project.biz_type
        next_type_val = _enum_value(next_type) or project.biz_type
        next_subtype = (
            _enum_value(data["biz_subtype"]) if "biz_subtype" in data else project.biz_subtype
        )
        next_detail = data["biz_detail"] if "biz_detail" in data else project.biz_detail
        if (
            next_type_val != project.biz_type
            or next_subtype != project.biz_subtype
            or (next_detail or None) != (project.biz_detail or None)
        ):
            raise ProjectIndustryLockedError()

    @staticmethod
    def _apply_industry_fields(project: Project, data: dict) -> None:
        if "biz_type" in data and data["biz_type"] is not None:
            project.biz_type = _enum_value(data["biz_type"]) or project.biz_type
        if "biz_subtype" in data:
            project.biz_subtype = _enum_value(data["biz_subtype"])
        if "biz_detail" in data:
            detail = data["biz_detail"]
            project.biz_detail = detail.strip() if isinstance(detail, str) and detail.strip() else None
        # 非监理检测清空子型；非其他清空详情
        if project.biz_type != EngineeringIndustry.SUPERVISION_TESTING.value:
            project.biz_subtype = None
        if project.biz_type != EngineeringIndustry.OTHER.value:
            project.biz_detail = None

    @staticmethod
    def _cleanup_project_files(project_id: str) -> None:
        """删除 FILES_ROOT/projects/{id}；路径须落在 FILES_ROOT 内。"""
        root = Path(get_settings().FILES_ROOT).resolve()
        target = (root / "projects" / project_id).resolve()
        try:
            target.relative_to(root)
        except ValueError:
            logger.warning("拒绝清理越界路径 project_id=%s", project_id)
            return
        if target.is_dir():
            shutil.rmtree(target, ignore_errors=True)

    @staticmethod
    def _to_public(project: Project) -> ProjectPublic:
        return ProjectPublic(
            id=project.id,
            title=project.title,
            biz_type=project.biz_type,
            biz_subtype=project.biz_subtype,
            biz_detail=project.biz_detail,
            appellation=project.appellation,
            current_step=project.current_step,
            parse_status=project.parse_status,
            knowledge_ids=_loads_knowledge_ids(project.knowledge_ids_json),
            created_at=project.created_at,
            updated_at=project.updated_at,
        )
