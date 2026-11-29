"""项目请求/响应 DTO。"""

from datetime import datetime

from pydantic import BaseModel, Field, field_validator, model_validator

from app.domains.projects.enums import EngineeringIndustry, SupervisionTestingSubtype


def _reject_blank_str(value: object, *, label: str) -> object:
    if isinstance(value, str) and not value.strip():
        raise ValueError(f"请填写{label}")
    return value


class ProjectCreateRequest(BaseModel):
    """通用创建不含工作流字段；步骤仅由解析/规划/目录/正文确认用例推进。"""

    title: str = Field(..., min_length=1, max_length=200)
    # 默认「其他」仅兼容旧调用；空串拒绝，且「其他」须带 biz_detail
    biz_type: EngineeringIndustry = Field(default=EngineeringIndustry.OTHER)
    biz_subtype: SupervisionTestingSubtype | None = Field(default=None)
    biz_detail: str | None = Field(default=None, max_length=80)
    appellation: str | None = Field(default=None, max_length=64)
    knowledge_ids: list[str] = Field(default_factory=list)

    @field_validator("biz_type", mode="before")
    @classmethod
    def _reject_blank_biz_type(cls, value: object) -> object:
        # 创建入口禁止空串静默落「其他」
        return _reject_blank_str(value, label="工程类别")

    @field_validator("biz_detail", mode="before")
    @classmethod
    def _strip_biz_detail(cls, value: object) -> object:
        if isinstance(value, str):
            cleaned = value.strip()
            return cleaned or None
        return value

    @model_validator(mode="after")
    def _require_industry_fields(self) -> "ProjectCreateRequest":
        if self.biz_type == EngineeringIndustry.OTHER:
            detail = (self.biz_detail or "").strip()
            if not detail:
                raise ValueError("选择「其他」时须填写具体工程/服务类别")
            if len(detail) > 80:
                raise ValueError("具体类别最多 80 字")
            self.biz_detail = detail
            self.biz_subtype = None
        elif self.biz_type == EngineeringIndustry.SUPERVISION_TESTING:
            if self.biz_subtype is None:
                raise ValueError("选择「监理检测」时须确认子型")
            self.biz_detail = None
        else:
            self.biz_subtype = None
            self.biz_detail = None
        return self


class ProjectUpdateRequest(BaseModel):
    """通用 PATCH 不含 current_step / parse_status，防止客户端跳步。"""

    title: str | None = Field(default=None, min_length=1, max_length=200)
    biz_type: EngineeringIndustry | None = Field(default=None)
    biz_subtype: SupervisionTestingSubtype | None = Field(default=None)
    biz_detail: str | None = Field(default=None, max_length=80)
    appellation: str | None = Field(default=None, max_length=64)
    knowledge_ids: list[str] | None = None

    @field_validator("biz_type", mode="before")
    @classmethod
    def _reject_blank_biz_type(cls, value: object) -> object:
        if value is None:
            return value
        return _reject_blank_str(value, label="工程类别")

    @field_validator("biz_detail", mode="before")
    @classmethod
    def _strip_biz_detail(cls, value: object) -> object:
        if isinstance(value, str):
            cleaned = value.strip()
            return cleaned or None
        return value

    @model_validator(mode="after")
    def _validate_industry_patch(self) -> "ProjectUpdateRequest":
        # 仅在本请求显式改行业字段时校验完备性；与库内旧值的合并由 service 完成
        if self.biz_type == EngineeringIndustry.OTHER:
            if self.biz_detail is None or not str(self.biz_detail).strip():
                raise ValueError("选择「其他」时须填写具体工程/服务类别")
            self.biz_subtype = None
        elif self.biz_type == EngineeringIndustry.SUPERVISION_TESTING:
            if self.biz_subtype is None:
                raise ValueError("选择「监理检测」时须确认子型")
            self.biz_detail = None
        elif self.biz_type is not None:
            self.biz_subtype = None
            self.biz_detail = None
        return self


class ProjectPublic(BaseModel):
    id: str
    title: str
    # 读出口用 str：库内可能仍有历史「工程」等待确认值
    biz_type: str
    biz_subtype: str | None = None
    biz_detail: str | None = None
    appellation: str | None
    current_step: str
    parse_status: str | None
    knowledge_ids: list[str] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class WritingManifestItem(BaseModel):
    id: str
    revision: int
    updated_at: datetime | None = None
    status: str | None = None


class WritingChapterManifestItem(WritingManifestItem):
    outline_node_id: str
    title: str


class WritingManifestPublic(BaseModel):
    """外部协同先读取的轻量工作树快照，不含任何文件系统路径。"""

    project_id: str
    current_step: str
    parse_status: str | None = None
    parse: WritingManifestItem | None = None
    plan: WritingManifestItem | None = None
    outline: WritingManifestItem
    chapters: list[WritingChapterManifestItem] = Field(default_factory=list)
    available_actions: list[str] = Field(default_factory=list)


class ProjectRollbackRequest(BaseModel):
    """回退到更早步骤；仅允许 extract / plan / outline。"""

    to: str = Field(..., pattern="^(extract|plan|outline)$")


class ProjectRollbackResponse(BaseModel):
    project_id: str
    from_step: str
    to_step: str
    cancelled_jobs: int
    cleared_chapters: int
    cleared_outline: bool
    cleared_plan: bool
    snapshot_id: str | None = None


class ProjectSnapshotPublic(BaseModel):
    """回退 / 恢复前自动保存的项目快照摘要。"""

    id: str
    from_step: str
    to_step: str
    reason: str = "rollback"
    created_at: datetime
    actor_user_id: str | None = None
    outline_nodes: int = 0
    chapters: int = 0
    chapters_with_content: int = 0
    has_plan: bool = False


class ProjectSnapshotListPublic(BaseModel):
    items: list[ProjectSnapshotPublic]
    keep_limit: int


class ProjectSnapshotRestoreRequest(BaseModel):
    """恢复快照请求体（可省略）。"""

    # 旧快照未记录标段时，用户明确承担风险后才允许在多标段项目恢复
    confirm_unknown_lot: bool = False


class ProjectSnapshotRestoreResponse(BaseModel):
    project_id: str
    snapshot_id: str
    restored_step: str
    pre_restore_snapshot_id: str
    cancelled_jobs: int
    restored_outline_nodes: int
    restored_chapters: int
    restored_plan: bool
    skipped_refs: int


class ProjectFactCandidatePublic(BaseModel):
    id: str
    candidate_value: str
    source_kind: str
    source_label: str
    source_file_id: str | None = None
    source_file_name: str | None = None
    source_anchor: str | None = None
    created_at: datetime | None = None


class ProjectFactPublic(BaseModel):
    id: str
    project_id: str
    fact_key: str
    fact_value: str
    source_anchor: str | None = None
    status: str
    scope: str
    revision: int
    source_file_id: str | None = None
    updated_at: datetime | None = None
    candidates: list[ProjectFactCandidatePublic] = Field(default_factory=list)


class ProjectFactResolveRequest(BaseModel):
    """三选一：采用候选 / 保留当前 / 自定义值。"""

    candidate_id: str | None = Field(default=None, max_length=36)
    keep_current: bool = False
    custom_value: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def _exactly_one(self) -> "ProjectFactResolveRequest":
        chosen = [self.candidate_id is not None, self.keep_current, self.custom_value is not None]
        if sum(chosen) != 1:
            raise ValueError("candidate_id / keep_current / custom_value 必须且只能给一个")
        if self.custom_value is not None and not self.custom_value.strip():
            raise ValueError("custom_value 不能为空")
        return self


class ProjectFactListPublic(BaseModel):
    items: list[ProjectFactPublic]


class ProjectFactPatchRequest(BaseModel):
    fact_value: str | None = Field(default=None, max_length=2000)
    status: str | None = Field(default=None, max_length=16)
    source_anchor: str | None = Field(default=None, max_length=500)
