"""AI 设置 HTTP 接口。"""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.response import success
from app.domains.auth.deps import get_current_user
from app.domains.auth.models import User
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


@router.get("/providers")
def list_providers(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    items = SettingsAiService(db).list_providers(user.id)
    return success(data=[item.model_dump(mode="json") for item in items])


@router.post("/providers")
def create_provider(
    payload: ProviderCreateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = SettingsAiService(db).create_provider(user.id, payload)
    return success(data=data.model_dump(mode="json"))


@router.patch("/providers/{provider_id}")
def update_provider(
    provider_id: str,
    payload: ProviderUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = SettingsAiService(db).update_provider(user.id, provider_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.delete("/providers/{provider_id}")
def delete_provider(
    provider_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    SettingsAiService(db).delete_provider(user.id, provider_id)
    return success(data=None)


@router.post("/providers/{provider_id}/test")
async def test_provider_connection(
    provider_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = await SettingsAiService(db).test_provider_connection(user.id, provider_id)
    return success(data=data.model_dump(mode="json"))


@router.post("/providers/{provider_id}/models")
def create_provider_model(
    provider_id: str,
    payload: ProviderModelCreateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = SettingsAiService(db).create_model(user.id, provider_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.patch("/providers/{provider_id}/models/{model_id}")
def update_provider_model(
    provider_id: str,
    model_id: str,
    payload: ProviderModelUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = SettingsAiService(db).update_model(user.id, provider_id, model_id, payload)
    return success(data=data.model_dump(mode="json"))


@router.delete("/providers/{provider_id}/models/{model_id}")
def delete_provider_model(
    provider_id: str,
    model_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    SettingsAiService(db).delete_model(user.id, provider_id, model_id)
    return success(data=None)


@router.get("/defaults")
def get_defaults(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = SettingsAiService(db).get_defaults(user.id)
    return success(data=data.model_dump(mode="json"))


@router.put("/defaults")
def update_defaults(
    payload: AiDefaultsUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = SettingsAiService(db).update_defaults(user.id, payload)
    return success(data=data.model_dump(mode="json"))


@router.get("/mineru")
def get_mineru_settings(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = SettingsAiService(db).get_mineru_settings(user.id)
    return success(data=data.model_dump(mode="json"))


@router.put("/mineru")
def update_mineru_settings(
    payload: MineruSettingsUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = SettingsAiService(db).update_mineru_settings(user.id, payload)
    return success(data=data.model_dump(mode="json"))


@router.post("/mineru/test")
async def test_mineru_connection(
    payload: MineruTestRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    data = await SettingsAiService(db).test_mineru(user.id, payload)
    return success(data=data.model_dump(mode="json"))
