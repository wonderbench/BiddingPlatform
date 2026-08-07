"""AI 设置仓储。"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.settings_ai.models import (
    MINERU_SYSTEM_ID,
    AiProvider,
    AiProviderModel,
    MineruSettings,
    UserAiDefaults,
)


class SettingsAiRepository:
    def __init__(self, db: Session) -> None:
        self._db = db

    def list_providers(self, user_id: str | None = None) -> list[AiProvider]:
        system_stmt = (
            select(AiProvider)
            .where(AiProvider.user_id.is_(None))
            .order_by(AiProvider.created_at.asc())
        )
        system = list(self._db.scalars(system_stmt).all())
        if system:
            return system
        if user_id is None:
            return []
        stmt = (
            select(AiProvider)
            .where(AiProvider.user_id == user_id)
            .order_by(AiProvider.created_at.asc())
        )
        return list(self._db.scalars(stmt).all())

    def get_provider_for_user(self, provider_id: str, user_id: str) -> AiProvider | None:
        stmt = select(AiProvider).where(
            AiProvider.id == provider_id,
            AiProvider.user_id == user_id,
        )
        return self._db.scalars(stmt).first()

    def get_resolved_provider(self, provider_id: str, user_id: str) -> AiProvider | None:
        stmt = select(AiProvider).where(
            AiProvider.id == provider_id,
            AiProvider.user_id.is_(None),
        )
        row = self._db.scalars(stmt).first()
        if row is not None:
            return row
        return self.get_provider_for_user(provider_id, user_id)

    def add_provider(self, provider: AiProvider) -> AiProvider:
        self._db.add(provider)
        self._db.flush()
        return provider

    def delete_provider(self, provider: AiProvider) -> None:
        self._db.delete(provider)

    def list_models_for_provider(self, provider_id: str) -> list[AiProviderModel]:
        stmt = (
            select(AiProviderModel)
            .where(AiProviderModel.provider_id == provider_id)
            .order_by(AiProviderModel.created_at.asc())
        )
        return list(self._db.scalars(stmt).all())

    def find_model_ref_by_model_id(self, user_id: str, model_id: str) -> str | None:
        """按供应商 model_id（如 deepseek-v4-flash）解析为 provider_id:row_id。"""
        needle = (model_id or "").strip().lower()
        if not needle:
            return None
        exact: str | None = None
        partial: str | None = None
        for provider in self.list_providers(user_id):
            if not provider.enabled:
                continue
            for model in self.list_models_for_provider(provider.id):
                if not model.enabled:
                    continue
                mid = (model.model_id or "").lower()
                ref = f"{provider.id}:{model.id}"
                if mid == needle:
                    exact = ref
                    break
                if partial is None and needle in mid:
                    partial = ref
            if exact:
                break
        return exact or partial

    def get_model(self, model_id: str, provider_id: str) -> AiProviderModel | None:
        stmt = select(AiProviderModel).where(
            AiProviderModel.id == model_id,
            AiProviderModel.provider_id == provider_id,
        )
        return self._db.scalars(stmt).first()

    def add_model(self, model: AiProviderModel) -> AiProviderModel:
        self._db.add(model)
        self._db.flush()
        return model

    def delete_model(self, model: AiProviderModel) -> None:
        self._db.delete(model)

    def get_defaults(self, user_id: str) -> UserAiDefaults | None:
        stmt = select(UserAiDefaults).where(UserAiDefaults.user_id == user_id)
        return self._db.scalars(stmt).first()

    def upsert_defaults(self, row: UserAiDefaults) -> UserAiDefaults:
        existing = self.get_defaults(row.user_id)
        if existing is None:
            self._db.add(row)
            self._db.flush()
            return row
        existing.plan_model_ref = row.plan_model_ref
        existing.write_model_ref = row.write_model_ref
        existing.rewrite_model_ref = row.rewrite_model_ref
        self._db.flush()
        return existing

    def get_mineru(self) -> MineruSettings | None:
        return self._db.get(MineruSettings, MINERU_SYSTEM_ID)

    def upsert_mineru(self, row: MineruSettings) -> MineruSettings:
        existing = self.get_mineru()
        if existing is None:
            self._db.add(row)
            self._db.flush()
            return row
        existing.token_enc = row.token_enc
        existing.model_version = row.model_version
        if row.updated_by is not None:
            existing.updated_by = row.updated_by
        self._db.flush()
        return existing
