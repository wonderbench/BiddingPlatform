"""知识库域 LLM 结构化输出 DTO。"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class KnowledgeEnrichLlmOutput(_StrictModel):
    keywords: list[str] = Field(min_length=5, max_length=10)
    summary: str = Field(min_length=40, max_length=200)

    @field_validator("keywords", mode="before")
    @classmethod
    def _normalize_keywords(cls, v: Any) -> list[str]:
        if not isinstance(v, list):
            raise ValueError("keywords 须为数组")
        seen: set[str] = set()
        out: list[str] = []
        for item in v:
            kw = str(item).strip().replace("\n", "")
            if len(kw) < 2 or len(kw) > 32:
                continue
            if kw in seen:
                continue
            seen.add(kw)
            out.append(kw)
            if len(out) >= 10:
                break
        return out

    @field_validator("summary", mode="before")
    @classmethod
    def _normalize_summary(cls, v: Any) -> str:
        return str(v or "").strip()
