"""企业信息用例。"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from uuid import uuid4

from urllib.parse import quote

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.domains.auth.enums import UserRole
from app.domains.auth.errors import ViewerWriteForbiddenError
from app.domains.auth.models import User
from app.domains.enterprise.errors import EnterpriseAssetNotFoundError, EnterpriseUploadError
from app.domains.enterprise.models import EnterpriseProfile
from app.domains.enterprise.repository import EnterpriseRepository
from app.domains.enterprise.schemas import (
    EnterpriseAssetPublic,
    EnterpriseProfilePublic,
    EnterpriseProfileUpdateRequest,
)

MAX_ASSET_BYTES = 10 * 1024 * 1024
ALLOWED_EXT = {".png", ".jpg", ".jpeg", ".webp", ".gif"}


class EnterpriseService:
    def __init__(self, db: Session) -> None:
        self._db = db
        self._repo = EnterpriseRepository(db)
        self._files_root = Path(get_settings().FILES_ROOT)

    def get_profile(self, user: User) -> EnterpriseProfilePublic:
        row = self._repo.get_by_user_id(user.id)
        if row is None:
            return self._empty_public()
        return self._to_public(row)

    def put_profile(
        self,
        user: User,
        payload: EnterpriseProfileUpdateRequest,
    ) -> EnterpriseProfilePublic:
        if user.role == UserRole.VIEWER.value:
            raise ViewerWriteForbiddenError()

        row = self._repo.get_by_user_id(user.id)
        if row is None:
            row = EnterpriseProfile(user_id=user.id)

        if payload.basic_json is not None:
            row.basic_json = json.dumps(payload.basic_json, ensure_ascii=False)
        if payload.certificates_json is not None:
            row.certificates_json = json.dumps(payload.certificates_json, ensure_ascii=False)
        if payload.personnel_json is not None:
            row.personnel_json = json.dumps(payload.personnel_json, ensure_ascii=False)
        if payload.performance_json is not None:
            row.performance_json = json.dumps(payload.performance_json, ensure_ascii=False)
        if payload.finance_json is not None:
            row.finance_json = json.dumps(payload.finance_json, ensure_ascii=False)

        self._repo.save(row)
        self._db.commit()
        saved = self._repo.get_by_user_id(user.id)
        assert saved is not None
        return self._to_public(saved)

    def upload_asset(
        self,
        user: User,
        field: str,
        filename: str,
        content: bytes,
    ) -> EnterpriseAssetPublic:
        if user.role == UserRole.VIEWER.value:
            raise ViewerWriteForbiddenError()
        if not content:
            raise EnterpriseUploadError("文件内容为空")
        if len(content) > MAX_ASSET_BYTES:
            raise EnterpriseUploadError("单文件最大 10MB")

        ext = Path(filename).suffix.lower()
        if ext not in ALLOWED_EXT:
            raise EnterpriseUploadError("仅支持 PNG / JPEG / WebP / GIF")

        safe_field = "".join(c if c.isalnum() or c in "_-" else "_" for c in field)[:64] or "asset"
        asset_id = str(uuid4())
        safe_name = self._safe_filename(filename)
        rel_path = f"enterprise/{user.id}/{safe_field}_{asset_id}_{safe_name}"
        abs_path = self._files_root / rel_path

        tmp_dir = self._files_root / "tmp"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        abs_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = tmp_dir / f"{asset_id}{ext}"

        try:
            tmp_path.write_bytes(content)
            shutil.move(str(tmp_path), str(abs_path))
        except OSError as exc:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)
            raise EnterpriseUploadError(f"文件写入失败: {exc}") from exc

        url = self._asset_download_url(rel_path)
        return EnterpriseAssetPublic(url=url, path=rel_path)

    def resolve_asset_file(self, user: User, rel_path: str) -> tuple[Path, str, str]:
        """仅允许访问本人 enterprise/{user_id}/ 下的附件（禁止路径穿越）。"""
        normalized = self._normalize_enterprise_rel(rel_path)
        prefix = f"enterprise/{user.id}/"
        if not normalized.startswith(prefix):
            raise EnterpriseAssetNotFoundError()
        abs_path = (self._files_root / normalized).resolve()
        root = (self._files_root / "enterprise" / user.id).resolve()
        if not str(abs_path).startswith(str(root)) or not abs_path.is_file():
            raise EnterpriseAssetNotFoundError()
        ext = abs_path.suffix.lower()
        media = {
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".webp": "image/webp",
            ".gif": "image/gif",
        }.get(ext, "application/octet-stream")
        return abs_path, abs_path.name, media

    @staticmethod
    def _asset_download_url(rel_path: str) -> str:
        return f"/api/v1/enterprise/assets/file?path={quote(rel_path, safe='')}"

    @staticmethod
    def _normalize_enterprise_rel(raw: str) -> str:
        text = (raw or "").strip().lstrip("/")
        if text.startswith("files/"):
            text = text[len("files/") :]
        # 历史公开静态 URL：/files/enterprise/...
        return text.replace("\\", "/")

    @staticmethod
    def _empty_public() -> EnterpriseProfilePublic:
        return EnterpriseProfilePublic(
            basic_json={},
            certificates_json=[],
            personnel_json=[],
            performance_json=[],
            finance_json=[],
            updated_at=None,
        )

    @staticmethod
    def _to_public(row: EnterpriseProfile) -> EnterpriseProfilePublic:
        basic = EnterpriseService._load_json_object(row.basic_json)
        return EnterpriseProfilePublic(
            basic_json=EnterpriseService._rewrite_legacy_file_urls(basic),
            certificates_json=EnterpriseService._rewrite_legacy_file_urls(
                EnterpriseService._load_json_array(row.certificates_json)
            ),
            personnel_json=EnterpriseService._rewrite_legacy_file_urls(
                EnterpriseService._load_json_array(row.personnel_json)
            ),
            performance_json=EnterpriseService._rewrite_legacy_file_urls(
                EnterpriseService._load_json_array(row.performance_json)
            ),
            finance_json=EnterpriseService._rewrite_legacy_file_urls(
                EnterpriseService._load_json_array(row.finance_json)
            ),
            updated_at=row.updated_at,
        )

    @classmethod
    def _rewrite_legacy_file_urls(cls, data: object) -> object:
        """将历史 /files/enterprise/... 改为鉴权下载 URL。"""
        if isinstance(data, dict):
            return {k: cls._rewrite_legacy_file_urls(v) for k, v in data.items()}
        if isinstance(data, list):
            return [cls._rewrite_legacy_file_urls(v) for v in data]
        if isinstance(data, str) and "/files/enterprise/" in data:
            idx = data.find("/files/enterprise/")
            rel = data[idx + len("/files/") :]
            return cls._asset_download_url(rel)
        return data

    @staticmethod
    def _load_json_object(raw: str) -> dict:
        try:
            data = json.loads(raw or "{}")
            return data if isinstance(data, dict) else {}
        except json.JSONDecodeError:
            return {}

    @staticmethod
    def _load_json_array(raw: str) -> list:
        try:
            data = json.loads(raw or "[]")
            return data if isinstance(data, list) else []
        except json.JSONDecodeError:
            return []

    @staticmethod
    def _safe_filename(name: str) -> str:
        base = Path(name).name
        cleaned = "".join(c if c.isalnum() or c in "._-()" else "_" for c in base)
        return cleaned[:180] or "file"
