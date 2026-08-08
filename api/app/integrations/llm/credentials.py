"""按用户默认或请求覆盖解析模型凭证。"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.crypto import decrypt_secret
from app.domains.settings_ai.enums import ProviderProtocol
from app.domains.settings_ai.repository import SettingsAiRepository
from app.integrations.llm.base import LlmError


@dataclass(frozen=True)
class ResolvedLlm:
    model_ref: str
    model_id: str
    base_url: str
    api_key: str
    protocol: str


def _parse_ref(model_ref: str) -> tuple[str, str]:
    parts = model_ref.split(":", 1)
    if len(parts) != 2 or not parts[0] or not parts[1]:
        raise LlmError("模型引用格式无效，请在 AI 设置中重新选择默认模型")
    return parts[0], parts[1]


def resolve_llm_for_user(
    db: Session,
    user_id: str,
    *,
    model_ref: str | None,
    default_ref: str | None,
) -> ResolvedLlm:
    ref = (model_ref or default_ref or "").strip()
    if not ref:
        raise LlmError("未配置默认规划模型。请到「AI 设置」添加模型并设为默认，或手动编辑保存。")

    provider_id, provider_model_row_id = _parse_ref(ref)
    repo = SettingsAiRepository(db)
    provider = repo.get_resolved_provider(provider_id, user_id)
    if provider is None or not provider.enabled:
        raise LlmError("模型所属服务商不存在或已禁用")

    model_row = repo.get_model(provider_model_row_id, provider_id)
    if model_row is None or not model_row.enabled:
        raise LlmError("所选模型不存在或已禁用")

    if provider.protocol not in (ProviderProtocol.OPENAI.value,):
        raise LlmError("当前仅支持 OpenAI 兼容协议生成，请更换服务商或手动编辑")

    settings = get_settings()
    try:
        api_key = decrypt_secret(provider.api_key_enc, settings.credential_encryption_key)
    except Exception as exc:  # noqa: BLE001
        raise LlmError("API Key 解密失败，请重新保存服务商配置") from exc
    if not api_key.strip():
        raise LlmError("API Key 为空，请到「AI 设置」填写")

    return ResolvedLlm(
        model_ref=ref,
        model_id=model_row.model_id,
        base_url=provider.base_url,
        api_key=api_key,
        protocol=provider.protocol,
    )
