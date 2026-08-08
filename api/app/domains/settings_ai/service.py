"""AI 设置用例。"""

from uuid import uuid4

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.crypto import decrypt_secret, encrypt_secret, mask_secret
from app.domains.admin.logging import record_activity
from app.domains.auth.enums import UserRole
from app.domains.auth.models import User
from app.domains.settings_ai.enums import ProviderProtocol
from app.domains.settings_ai.errors import (
    ConnectionTestError,
    ModelNotFoundError,
    ProviderNotFoundError,
    UnsupportedProviderProtocolError,
)
from app.domains.settings_ai.models import MINERU_SYSTEM_ID, AiProvider, AiProviderModel, MineruSettings, UserAiDefaults
from app.domains.settings_ai.repository import SettingsAiRepository
from app.domains.settings_ai.schemas import (
    AiDefaultsPublic,
    AiDefaultsUpdateRequest,
    ConnectionTestResult,
    MineruSettingsPublic,
    MineruSettingsUpdateRequest,
    MineruTestRequest,
    MineruWorkerPublic,
    ProviderCreateRequest,
    ProviderModelCreateRequest,
    ProviderModelPublic,
    ProviderModelUpdateRequest,
    ProviderPublic,
    ProviderUpdateRequest,
    ProviderWorkerPublic,
)
from app.integrations.llm_provider import test_llm_connection
from app.integrations.mineru import test_mineru_token


class SettingsAiService:
    def __init__(self, db: Session) -> None:
        self._db = db
        self._repo = SettingsAiRepository(db)
        self._settings = get_settings()

    def list_providers(self, user: User) -> list[ProviderPublic | ProviderWorkerPublic]:
        providers = self._repo.list_providers(user.id)
        if user.role == UserRole.ADMIN.value:
            return [self._to_provider_public(p) for p in providers]
        return [self._to_provider_worker_public(p) for p in providers]

    def _reject_unsupported_protocol(self, protocol: ProviderProtocol | str) -> None:
        # 生成链路仅 OpenAI 兼容；拒绝 Anthropic 以免「保存成功、生成必败」
        value = protocol.value if isinstance(protocol, ProviderProtocol) else str(protocol)
        if value != ProviderProtocol.OPENAI.value:
            raise UnsupportedProviderProtocolError(
                "当前仅支持 OpenAI 兼容协议，请改用 DeepSeek/Kimi 等兼容端点"
            )

    def create_provider(self, user: User, payload: ProviderCreateRequest) -> ProviderPublic:
        self._reject_unsupported_protocol(payload.protocol)
        enc = encrypt_secret(payload.api_key, self._settings.credential_encryption_key)
        provider = AiProvider(
            id=str(uuid4()),
            user_id=None,
            name=payload.name.strip(),
            protocol=payload.protocol.value,
            base_url=payload.base_url.strip(),
            api_key_enc=enc,
            enabled=payload.enabled,
        )
        self._repo.add_provider(provider)
        self._db.commit()
        self._db.refresh(provider)
        record_activity(
            self._db,
            actor_user_id=user.id,
            actor_username=user.username,
            action="settings.provider.create",
            resource_type="ai_provider",
            resource_id=provider.id,
            summary=f"新增模型服务商 {provider.name}",
        )
        self._db.commit()
        return self._to_provider_public(provider)

    def update_provider(
        self,
        user: User,
        provider_id: str,
        payload: ProviderUpdateRequest,
    ) -> ProviderPublic:
        provider = self._require_provider(provider_id)
        data = payload.model_dump(exclude_unset=True)
        if "protocol" in data and data["protocol"] is not None:
            self._reject_unsupported_protocol(data["protocol"])
            provider.protocol = data["protocol"].value
        if "name" in data and data["name"] is not None:
            provider.name = data["name"].strip()
        if "base_url" in data and data["base_url"] is not None:
            provider.base_url = data["base_url"].strip()
        if "api_key" in data and data["api_key"] is not None:
            provider.api_key_enc = encrypt_secret(data["api_key"], self._settings.credential_encryption_key)
        if "enabled" in data and data["enabled"] is not None:
            provider.enabled = data["enabled"]
        self._db.commit()
        self._db.refresh(provider)
        record_activity(
            self._db,
            actor_user_id=user.id,
            actor_username=user.username,
            action="settings.provider.update",
            resource_type="ai_provider",
            resource_id=provider.id,
            summary=f"更新模型服务商 {provider.name}",
        )
        self._db.commit()
        return self._to_provider_public(provider)

    def delete_provider(self, user: User, provider_id: str) -> None:
        provider = self._require_provider(provider_id)
        name = provider.name
        self._repo.delete_provider(provider)
        self._db.commit()
        record_activity(
            self._db,
            actor_user_id=user.id,
            actor_username=user.username,
            action="settings.provider.delete",
            resource_type="ai_provider",
            resource_id=provider_id,
            summary=f"删除模型服务商 {name}",
        )
        self._db.commit()

    async def test_provider_connection(self, user: User, provider_id: str) -> ConnectionTestResult:
        provider = self._require_provider(provider_id)
        api_key = decrypt_secret(provider.api_key_enc, self._settings.credential_encryption_key)
        ok, message, latency_ms = await test_llm_connection(
            provider.protocol,
            provider.base_url,
            api_key,
        )
        if not ok:
            raise ConnectionTestError(message=message)
        return ConnectionTestResult(ok=True, message=message, latency_ms=latency_ms)

    def create_model(
        self,
        user: User,
        provider_id: str,
        payload: ProviderModelCreateRequest,
    ) -> ProviderModelPublic:
        self._require_provider(provider_id)
        model = AiProviderModel(
            id=str(uuid4()),
            provider_id=provider_id,
            model_id=payload.model_id.strip(),
            display_name=payload.display_name.strip(),
            enabled=payload.enabled,
        )
        self._repo.add_model(model)
        self._db.commit()
        self._db.refresh(model)
        record_activity(
            self._db,
            actor_user_id=user.id,
            actor_username=user.username,
            action="settings.provider.model.create",
            resource_type="ai_provider",
            resource_id=provider_id,
            summary=f"新增模型 {model.display_name}",
        )
        self._db.commit()
        return self._to_model_public(model)

    def update_model(
        self,
        user: User,
        provider_id: str,
        model_id: str,
        payload: ProviderModelUpdateRequest,
    ) -> ProviderModelPublic:
        self._require_provider(provider_id)
        model = self._require_model(provider_id, model_id)
        data = payload.model_dump(exclude_unset=True)
        if "model_id" in data and data["model_id"] is not None:
            model.model_id = data["model_id"].strip()
        if "display_name" in data and data["display_name"] is not None:
            model.display_name = data["display_name"].strip()
        if "enabled" in data and data["enabled"] is not None:
            model.enabled = data["enabled"]
        self._db.commit()
        self._db.refresh(model)
        return self._to_model_public(model)

    def delete_model(self, user: User, provider_id: str, model_id: str) -> None:
        self._require_provider(provider_id)
        model = self._require_model(provider_id, model_id)
        self._repo.delete_model(model)
        self._db.commit()

    def get_defaults(self, user_id: str) -> AiDefaultsPublic:
        row = self._repo.get_defaults(user_id)
        if row is None:
            return AiDefaultsPublic(plan_model=None, write_model=None, rewrite_model=None)
        return AiDefaultsPublic(
            plan_model=row.plan_model_ref,
            write_model=row.write_model_ref,
            rewrite_model=row.rewrite_model_ref,
        )

    def update_defaults(self, user: User, payload: AiDefaultsUpdateRequest) -> AiDefaultsPublic:
        existing = self._repo.get_defaults(user.id)
        plan = existing.plan_model_ref if existing else None
        write = existing.write_model_ref if existing else None
        rewrite = existing.rewrite_model_ref if existing else None
        data = payload.model_dump(exclude_unset=True)
        if "plan_model" in data:
            plan = data["plan_model"]
        if "write_model" in data:
            write = data["write_model"]
        if "rewrite_model" in data:
            rewrite = data["rewrite_model"]
        # 写入前校验引用存在，避免悬空默认导致生成阶段才失败
        self._assert_default_model_ref(plan)
        self._assert_default_model_ref(write)
        self._assert_default_model_ref(rewrite)
        row = UserAiDefaults(
            user_id=user.id,
            plan_model_ref=plan,
            write_model_ref=write,
            rewrite_model_ref=rewrite,
        )
        saved = self._repo.upsert_defaults(row)
        self._db.commit()
        return AiDefaultsPublic(
            plan_model=saved.plan_model_ref,
            write_model=saved.write_model_ref,
            rewrite_model=saved.rewrite_model_ref,
        )

    def get_mineru_settings(self, user: User) -> MineruSettingsPublic | MineruWorkerPublic:
        row = self._repo.get_mineru()
        if user.role == UserRole.ADMIN.value:
            if row is None:
                return MineruSettingsPublic(token_hint="", model_version="pipeline")
            plain = decrypt_secret(row.token_enc, self._settings.credential_encryption_key)
            return MineruSettingsPublic(
                token_hint=mask_secret(plain),
                model_version=row.model_version,
            )
        configured = row is not None and bool(row.token_enc)
        return MineruWorkerPublic(configured=configured)

    def update_mineru_settings(
        self,
        user: User,
        payload: MineruSettingsUpdateRequest,
    ) -> MineruSettingsPublic:
        existing = self._repo.get_mineru()
        token_enc: str
        model_version: str

        if existing is not None:
            token_enc = existing.token_enc
            model_version = existing.model_version
        else:
            if payload.token is None:
                raise ConnectionTestError(message="首次保存需提供 MinerU Token")
            token_enc = encrypt_secret(payload.token, self._settings.credential_encryption_key)
            model_version = payload.model_version or "pipeline"

        if payload.token is not None:
            token_enc = encrypt_secret(payload.token, self._settings.credential_encryption_key)
        if payload.model_version is not None:
            model_version = payload.model_version.strip()

        row = MineruSettings(
            id=MINERU_SYSTEM_ID,
            token_enc=token_enc,
            model_version=model_version,
            updated_by=user.id,
        )
        saved = self._repo.upsert_mineru(row)
        self._db.commit()
        plain = decrypt_secret(saved.token_enc, self._settings.credential_encryption_key)
        record_activity(
            self._db,
            actor_user_id=user.id,
            actor_username=user.username,
            action="settings.mineru.update",
            resource_type="mineru_settings",
            resource_id=MINERU_SYSTEM_ID,
            summary="更新 MinerU 配置",
        )
        self._db.commit()
        return MineruSettingsPublic(
            token_hint=mask_secret(plain),
            model_version=saved.model_version,
        )

    async def test_mineru(self, user: User, payload: MineruTestRequest) -> ConnectionTestResult:
        token = payload.token
        if token is None:
            row = self._repo.get_mineru()
            if row is None:
                raise ConnectionTestError(message="请先保存 MinerU Token")
            token = decrypt_secret(row.token_enc, self._settings.credential_encryption_key)

        ok, message, latency_ms = await test_mineru_token(token)
        if not ok:
            raise ConnectionTestError(message=message)
        return ConnectionTestResult(ok=True, message=message, latency_ms=latency_ms)

    def _require_provider(self, provider_id: str) -> AiProvider:
        provider = self._repo.get_resolved_provider(provider_id, "")
        if provider is None:
            raise ProviderNotFoundError()
        return provider

    def _require_model(self, provider_id: str, model_id: str) -> AiProviderModel:
        model = self._repo.get_model(model_id, provider_id)
        if model is None:
            raise ModelNotFoundError()
        return model

    def _assert_default_model_ref(self, ref: str | None) -> None:
        """空值可清空；非空须为 provider_id:model_row_id 且行存在。"""
        if ref is None:
            return
        text = str(ref).strip()
        if not text:
            return
        parts = text.split(":", 1)
        if len(parts) != 2 or not parts[0] or not parts[1]:
            raise ModelNotFoundError()
        if self._repo.get_model(parts[1], parts[0]) is None:
            raise ModelNotFoundError()

    def _to_provider_public(self, provider: AiProvider) -> ProviderPublic:
        plain_key = decrypt_secret(provider.api_key_enc, self._settings.credential_encryption_key)
        models = self._repo.list_models_for_provider(provider.id)
        return ProviderPublic(
            id=provider.id,
            name=provider.name,
            protocol=provider.protocol,
            base_url=provider.base_url,
            api_key_hint=mask_secret(plain_key),
            enabled=provider.enabled,
            models=[self._to_model_public(m) for m in models],
            created_at=provider.created_at,
            updated_at=provider.updated_at,
        )

    def _to_provider_worker_public(self, provider: AiProvider) -> ProviderWorkerPublic:
        models = self._repo.list_models_for_provider(provider.id)
        return ProviderWorkerPublic(
            id=provider.id,
            name=provider.name,
            protocol=provider.protocol,
            base_url=provider.base_url,
            enabled=provider.enabled,
            models=[self._to_model_public(m) for m in models],
            created_at=provider.created_at,
            updated_at=provider.updated_at,
        )

    @staticmethod
    def _to_model_public(model: AiProviderModel) -> ProviderModelPublic:
        return ProviderModelPublic(
            id=model.id,
            model_id=model.model_id,
            display_name=model.display_name,
            enabled=model.enabled,
        )
