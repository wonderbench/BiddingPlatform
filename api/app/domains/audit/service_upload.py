"""标书质检：招标/投标文件上传与落盘（AuditService 混入）。"""

from __future__ import annotations

import json
from pathlib import Path
from uuid import uuid4


from app.core.uploads import StagedUpload
from app.domains.audit.access import assert_audit_project_access
from app.domains.audit.enums import (
    AuditProjectStatus,
)
from app.domains.audit.errors import AuditStateError, AuditUploadError
from app.domains.audit.schemas import (
    AuditProjectPublic,
)
from app.domains.audit.text_extract import extract_plain_text, write_extracted_text
from app.domains.auth.models import User
from app.domains.jobs.enums import JobType
from app.domains.jobs.schemas import JobCreateInput



MAX_UPLOAD_BYTES = 50 * 1024 * 1024
# 仅接受可真实抽取全文的格式（.doc/.pdf 当前仅占位，拒绝上传）
ALLOWED_EXT = {".docx", ".txt", ".md", ".markdown"}


class AuditUploadMixin:
    def upload_tender(
        self,
        user: User,
        project_id: str,
        filename: str,
        staged: StagedUpload,
    ) -> AuditProjectPublic:
        row = assert_audit_project_access(self._db, user, project_id, write=True)
        if row.status not in (
            AuditProjectStatus.DRAFT.value,
            AuditProjectStatus.READY_CHECK.value,
            AuditProjectStatus.FAILED.value,
            AuditProjectStatus.PARSING.value,
        ):
            raise AuditStateError("已上传招文后请删除项目重建，或等待当前流程结束")

        rel_path = self._save_file(row.user_id, project_id, "tender", filename, staged)
        row.tender_path = rel_path
        row.tender_name = Path(filename).name[:512]
        row.framework_json = None
        row.framework_confirmed_at = None
        row.framework_source = None
        row.status = AuditProjectStatus.PARSING.value
        row.step = 1

        abs_file = self._files_root / rel_path
        plain = extract_plain_text(abs_file, row.tender_name or filename)
        text_rel = f"audit/{row.user_id}/{project_id}/tender_text_{uuid4().hex[:8]}.txt"
        row.tender_text_path = write_extracted_text(self._files_root, text_rel, plain)

        job = self._jobs.create_job(
            JobCreateInput(
                type=JobType.AUDIT_EXTRACT_FRAMEWORK.value,
                project_id=None,
                user_id=user.id,
                payload={"project_id": project_id},
            )
        )
        row.extract_job_id = job.id

        if not row.name or row.name == "未命名质检项目":
            stem = Path(filename).stem
            if stem:
                row.name = stem[:255]

        self._db.commit()
        self._db.refresh(row)
        return self._to_public(row)

    def upload_bid(
        self,
        user: User,
        project_id: str,
        filename: str,
        staged: StagedUpload,
        check_types: list[str],
    ) -> AuditProjectPublic:
        row = assert_audit_project_access(self._db, user, project_id, write=True)
        if row.status != AuditProjectStatus.READY_CHECK.value:
            raise AuditStateError("请先完成招标文件读标，且处于待质检状态")
        if row.framework_confirmed_at is None:
            raise AuditStateError("请先确认检查框架后再上传投标文件")
        if not check_types:
            raise AuditUploadError("请至少选择一种质检类型")

        rel_path = self._save_file(row.user_id, project_id, "bid", filename, staged)
        row.bid_path = rel_path
        row.bid_name = Path(filename).name[:512]
        row.check_types_json = json.dumps(check_types, ensure_ascii=False)

        abs_file = self._files_root / rel_path
        plain = extract_plain_text(abs_file, row.bid_name or filename)
        text_rel = f"audit/{row.user_id}/{project_id}/bid_text_{uuid4().hex[:8]}.txt"
        row.bid_text_path = write_extracted_text(self._files_root, text_rel, plain)

        row.status = AuditProjectStatus.READY_CHECK.value
        row.step = 3
        self._db.commit()
        self._db.refresh(row)
        return self._to_public(row)

    def _save_file(
        self,
        user_id: str,
        project_id: str,
        kind: str,
        filename: str,
        staged: StagedUpload,
    ) -> str:
        if staged.size == 0:
            raise AuditUploadError("文件内容为空")
        if staged.size > MAX_UPLOAD_BYTES:
            raise AuditUploadError("单文件最大 50MB")
        ext = Path(filename).suffix.lower()
        if ext not in ALLOWED_EXT:
            raise AuditUploadError("不支持的文件类型，请上传 .docx / .txt / .md")

        safe = self._safe_filename(filename)
        rel = f"audit/{user_id}/{project_id}/{kind}_{safe}"
        try:
            staged.promote(self._files_root, rel)
        except OSError as exc:
            staged.discard()
            raise AuditUploadError(f"文件写入失败: {exc}") from exc
        return rel

    @staticmethod
    def _safe_filename(name: str) -> str:
        base = Path(name).name
        cleaned = "".join(c if c.isalnum() or c in "._-()" else "_" for c in base)
        return cleaned[:180] or "file"
