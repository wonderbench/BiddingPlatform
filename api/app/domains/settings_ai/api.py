"""AI 设置 HTTP 接口。"""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.response import success
from app.domains.auth.deps import get_current_user
from app.domains.auth.enums import UserRole
from app.domains.auth.errors import ForbiddenRoleError
from app.domains.auth.models import User
from app.domains.settings_ai.errors import ApiKeyConfigForbiddenError
from app.domains.settings_ai.schemas import (
    AiDefaultsUpdateRequest,
    MineruSettingsUpdateRequest,
    MineruTestRequest,
    ProviderCreateRequest,
    ProviderModelCreateRequest,
    ProviderModelUpdateRequest,
    ProviderUpdateRequest,
)
from app.domains.settings_ai.service import SettingsAiService

router = APIRouter(prefix="/settings", tags=["settings-ai"])


def _require_admin_key_config(user: User = Depends(get_current_user)) -> User:
    if user.role != UserRole.ADMIN.value:
        raise ApiKeyConfigForbiddenError()
    return user


def _forbid_viewer_settings(user: User) -> None:
    if user.role == UserRole.VIEWER.value:
        raise ForbiddenRoleError()


@router.get("/providers")
def list_providers(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    _forbid_viewer_settings(user)
    items = SettingsAiService(db).list_providers(user)
    return success(data=[item.model_dump(mode="json") for item in items])


@router.post("/providers")
def create_provider(
    payload: ProviderCreateRequest,
    user: User = Depends(_require_admin_key_config),
    db: Session = Depends(get_db),
) -> dict:
    data = SettingsAiService(db).create_provider(user, payload)
    return success(data=data.model_dump(mode="json"))


@router.patch("/providers/{provider_id}")
def update_provider(
    provider_id: str,
    payload: ProviderUpdateRequest,
    user: User = Depends(_require_admin_key_config),
    db: Session = Depends(get_db),
) -> dict:
    data = SettingsAiService(db).update_provider(user, provider_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.delete("/providers/{provider_id}")
def delete_provider(
    provider_id: str,
    user: User = Depends(_require_admin_key_config),
    db: Session = Depends(get_db),
) -> dict:
    SettingsAiService(db).delete_provider(user, provider_id)
    return success(data=None)


@router.post("/providers/{provider_id}/test")
async def test_provider_connection(
    provider_id: str,
    user: User = Depends(_require_admin_key_config),
    db: Session = Depends(get_db),
) -> dict:
    data = await SettingsAiService(db).test_provider_connection(user, provider_id)
    return success(data=data.model_dump(mode="json"))


@router.post("/providers/{provider_id}/models")
def create_provider_model(
    provider_id: str,
    payload: ProviderModelCreateRequest,
    user: User = Depends(_require_admin_key_config),
    db: Session = Depends(get_db),
) -> dict:
    data = SettingsAiService(db).create_model(user, provider_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.patch("/providers/{provider_id}/models/{model_id}")
def update_provider_model(
    provider_id: str,
    model_id: str,
    payload: ProviderModelUpdateRequest,
    user: User = Depends(_require_admin_key_config),
    db: Session = Depends(get_db),
) -> dict:
    data = SettingsAiService(db).update_model(user, provider_id, model_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.delete("/providers/{provider_id}/models/{model_id}")
def delete_provider_model(
    provider_id: str,
    model_id: str,
    user: User = Depends(_require_admin_key_config),
    db: Session = Depends(get_db),
) -> dict:
    SettingsAiService(db).delete_model(user, provider_id, model_id)
    return success(data=None)


@router.get("/defaults")
def get_defaults(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    _forbid_viewer_settings(user)
    data = SettingsAiService(db).get_defaults(user.id)
    return success(data=data.model_dump(mode="json"))


@router.put("/defaults")
def update_defaults(
    payload: AiDefaultsUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    _forbid_viewer_settings(user)
    data = SettingsAiService(db).update_defaults(user, payload)
    return success(data=data.model_dump(mode="json"))


@router.get("/mineru")
def get_mineru_settings(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    _forbid_viewer_settings(user)
    data = SettingsAiService(db).get_mineru_settings(user)
    return success(data=data.model_dump(mode="json"))


@router.put("/mineru")
def update_mineru_settings(
    payload: MineruSettingsUpdateRequest,
    user: User = Depends(_require_admin_key_config),
    db: Session = Depends(get_db),
) -> dict:
    data = SettingsAiService(db).update_mineru_settings(user, payload)
    return success(data=data.model_dump(mode="json"))


@router.post("/mineru/test")
async def test_mineru_connection(
    payload: MineruTestRequest,
    user: User = Depends(_require_admin_key_config),
    db: Session = Depends(get_db),
) -> dict:
    data = await SettingsAiService(db).test_mineru(user, payload)
    return success(data=data.model_dump(mode="json"))
