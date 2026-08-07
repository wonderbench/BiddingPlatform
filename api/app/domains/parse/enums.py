"""解析状态与模式。"""

from enum import StrEnum


class ParseMode(StrEnum):
    MINERU = "mineru"
    MARKDOWN = "markdown"


class ParseQualityTier(StrEnum):
    """解析质量档：light 仅启发式；quality 叠加概况 LLM + 评分 LLM。"""

    LIGHT = "light"
    QUALITY = "quality"


class ParseModelTier(StrEnum):
    """工作模型档（UI）；当前三档均解析为 deepseek-v4-flash。"""

    STANDARD = "standard"
    FLAGSHIP = "flagship"
    EXPERT = "expert"


# 三档暂统一指向 flash，后续再按档位映射不同 model_id
PARSE_MODEL_TIER_MODEL_IDS: dict[str, str] = {
    ParseModelTier.STANDARD.value: "deepseek-v4-flash",
    ParseModelTier.FLAGSHIP.value: "deepseek-v4-flash",
    ParseModelTier.EXPERT.value: "deepseek-v4-flash",
}


class ParseStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    MANUAL = "manual"
