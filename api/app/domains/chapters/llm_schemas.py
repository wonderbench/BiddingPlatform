"""章节域 LLM 结构化输出 DTO（配图关键词等）。"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ImageKeywordsLlmOutput(_StrictModel):
    keywords: list[str] = Field(min_length=4, max_length=16)

    @field_validator("keywords", mode="before")
    @classmethod
    def _normalize(cls, v: Any) -> list[str]:
        if not isinstance(v, list):
            raise ValueError("keywords 须为数组")
        seen: set[str] = set()
        out: list[str] = []
        for item in v:
            kw = str(item).strip().replace("\n", "")
            if len(kw) < 2 or len(kw) > 16:
                continue
            if kw in seen:
                continue
            seen.add(kw)
            out.append(kw)
        return out
