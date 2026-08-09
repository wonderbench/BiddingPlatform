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

    映射表见 PARSE_MODEL_TIER_MODEL_IDS：
    standard→deepseek-v4-flash；flagship→deepseek-v4-pro；
    expert→moonshot-v1-128k（Kimi 预留，API 未接前会回退 flash）。
    """

    STANDARD = "standard"
    FLAGSHIP = "flagship"
    EXPERT = "expert"


FALLBACK_MODEL_ID = "deepseek-v4-flash"
# 旗舰档目标型号（须在 AI 设置登记后才会实调；否则回退 flash）
FLAGSHIP_MODEL_ID = "deepseek-v4-pro"
# 专家档预留：Kimi 长窗；供应商未接入前 resolve 记 model_fallback
EXPERT_MODEL_ID = "moonshot-v1-128k"

# 缺型号时 resolve 会回退 flash 并记 model_fallback
PARSE_MODEL_TIER_MODEL_IDS: dict[str, str] = {
    ParseModelTier.STANDARD.value: FALLBACK_MODEL_ID,
    ParseModelTier.FLAGSHIP.value: FLAGSHIP_MODEL_ID,
    ParseModelTier.EXPERT.value: EXPERT_MODEL_ID,
}


class ParseStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    # Job 已跑完但关键抽取（评分/概况）明显不完整，前端应警示而非纯绿灯
    PARTIAL = "partial"
    FAILED = "failed"
    MANUAL = "manual"
