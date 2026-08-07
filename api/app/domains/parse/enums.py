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
    """工作模型档（UI）。

    映射表见 PARSE_MODEL_TIER_MODEL_IDS。
    当前库内仅配置 deepseek-v4-flash，三档暂同指向 flash；
    更高型号须产品确认后再改映射（§13 节流）。
    """

    STANDARD = "standard"
    FLAGSHIP = "flagship"
    EXPERT = "expert"


FALLBACK_MODEL_ID = "deepseek-v4-flash"

# 待拍板前三档均 flash；缺型号时 resolve 会回退 flash 并记 model_fallback
PARSE_MODEL_TIER_MODEL_IDS: dict[str, str] = {
    ParseModelTier.STANDARD.value: FALLBACK_MODEL_ID,
    ParseModelTier.FLAGSHIP.value: FALLBACK_MODEL_ID,
    ParseModelTier.EXPERT.value: FALLBACK_MODEL_ID,
}


class ParseStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    MANUAL = "manual"
