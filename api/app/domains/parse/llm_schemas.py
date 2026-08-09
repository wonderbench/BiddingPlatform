"""解析域 LLM 结构化输出 DTO（§7）——留在 parse 域，不进 LLM adapter。"""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

_SUMMARY_H1_RE = re.compile(r"(?m)^#\s+项目概况\s*$")


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class OverviewFacts(_StrictModel):
    """概况事实槽位；标量仅 str|null，数组最多 20。"""

    project_name: str | None = None
    project_no: str | None = None
    purchaser: str | None = None
    location: str | None = None
    lot: str | None = None
    scope: str | None = None
    scale: str | None = None
    duration: str | None = None
    budget: str | None = None
    standards: list[str] = Field(default_factory=list, max_length=20)
    acceptance: list[str] = Field(default_factory=list, max_length=20)
    mandatory_constraints: list[str] = Field(default_factory=list, max_length=20)

    @field_validator(
        "project_name",
        "project_no",
        "purchaser",
        "location",
        "lot",
        "scope",
        "scale",
        "duration",
        "budget",
        mode="before",
    )
    @classmethod
    def _scalar_str_or_none(cls, v: Any) -> str | None:
        if v is None:
            return None
        if not isinstance(v, str):
            raise ValueError("标量事实须为字符串或 null")
        text = v.strip()
        return text or None

    @field_validator("standards", "acceptance", "mandatory_constraints", mode="before")
    @classmethod
    def _str_list(cls, v: Any) -> list[str]:
        if v is None:
            return []
        if not isinstance(v, list):
            raise ValueError("数组事实须为字符串列表")
        out: list[str] = []
        for item in v:
            if not isinstance(item, str):
                raise ValueError("数组事实项须为字符串")
            s = item.strip()
            if s:
                out.append(s[:500])
        return out


class OverviewLlmOutput(_StrictModel):
    """parse.overview.extract / merge 输出。"""

    summary_md: str = Field(min_length=1, max_length=1800)
    facts: OverviewFacts
    missing_fields: list[str] = Field(default_factory=list, max_length=40)

    @field_validator("summary_md")
    @classmethod
    def _summary_has_unique_h1(cls, v: str) -> str:
        text = (v or "").strip()
        hits = _SUMMARY_H1_RE.findall(text)
        if len(hits) != 1:
            raise ValueError("summary_md 须含唯一一级标题「# 项目概况」")
        return text

    @field_validator("missing_fields", mode="before")
    @classmethod
    def _missing_fields_list(cls, v: Any) -> list[str]:
        if v is None:
            return []
        if not isinstance(v, list):
            raise ValueError("missing_fields 须为字符串列表")
        out: list[str] = []
        for item in v:
            if not isinstance(item, str):
                raise ValueError("missing_fields 项须为字符串")
            s = item.strip()
            if s:
                out.append(s[:80])
        return out


class OverviewFactsLlmOutput(_StrictModel):
    """parse.overview.facts：仅原子事实，不含长文概况。"""

    facts: OverviewFacts
    missing_fields: list[str] = Field(default_factory=list, max_length=40)

    @field_validator("missing_fields", mode="before")
    @classmethod
    def _missing_fields_list(cls, v: Any) -> list[str]:
        return OverviewLlmOutput._missing_fields_list(v)


class OverviewSummaryLlmOutput(_StrictModel):
    """parse.overview.summary：基于已确认事实生成概况正文。"""

    summary_md: str = Field(min_length=1, max_length=1800)

    @field_validator("summary_md")
    @classmethod
    def _summary_has_unique_h1(cls, v: str) -> str:
        return OverviewLlmOutput._summary_has_unique_h1(v)


class OverviewChunkFact(_StrictModel):
    field: str = Field(min_length=1, max_length=64)
    value: str = Field(min_length=1, max_length=500)
    evidence: str = Field(min_length=1, max_length=80)


class OverviewChunkLlmOutput(_StrictModel):
    """parse.overview.chunk 输出。"""

    facts: list[OverviewChunkFact] = Field(default_factory=list, max_length=24)
    requirements: list[str] = Field(default_factory=list, max_length=20)
    standards: list[str] = Field(default_factory=list, max_length=20)

    @field_validator("requirements", "standards", mode="before")
    @classmethod
    def _str_lists(cls, v: Any) -> list[str]:
        if v is None:
            return []
        if not isinstance(v, list):
            raise ValueError("须为字符串列表")
        out: list[str] = []
        for item in v:
            if not isinstance(item, str):
                raise ValueError("列表项须为字符串")
            s = item.strip()
            if s:
                out.append(s[:500])
        return out


class ScoreLlmItem(_StrictModel):
    section: str | None = None
    name: str = Field(min_length=1, max_length=200)
    points: float | int | None = None
    detail: str = Field(min_length=1, max_length=4000)
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    evidence: str | None = Field(default=None, max_length=120)

    @field_validator("section", mode="before")
    @classmethod
    def _section_opt(cls, v: Any) -> str | None:
        if v is None:
            return None
        if not isinstance(v, str):
            raise ValueError("section 须为字符串或 null")
        text = v.strip()
        return text[:120] or None


class VetoLlmItem(_StrictModel):
    name: str = Field(min_length=1, max_length=200)
    detail: str = Field(min_length=1, max_length=2000)
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    evidence: str | None = Field(default=None, max_length=120)


class ScoreExtractLlmOutput(_StrictModel):
    """parse.score.extract 输出。"""

    scores: list[ScoreLlmItem] = Field(default_factory=list, max_length=80)
    veto: list[VetoLlmItem] = Field(default_factory=list, max_length=40)


class TechDirItem(_StrictModel):
    title: str = Field(min_length=1, max_length=120)
    level: int = Field(ge=1, le=6)
    evidence: str | None = Field(default=None, max_length=80)


class TechDirLlmOutput(_StrictModel):
    """parse.tech_dir.extract 输出。"""

    tech_dir: list[TechDirItem] = Field(default_factory=list, max_length=40)

    @model_validator(mode="after")
    def _levels_continuous(self) -> TechDirLlmOutput:
        _assert_levels_continuous([x.level for x in self.tech_dir], require_first_one=False)
        return self


class TocItem(_StrictModel):
    title: str = Field(min_length=1, max_length=120)
    level: int = Field(ge=1, le=6)


class TocFormatLlmOutput(_StrictModel):
    """parse.toc.format 输出。"""

    toc: list[TocItem] = Field(default_factory=list, max_length=80)

    @model_validator(mode="after")
    def _levels_ok(self) -> TocFormatLlmOutput:
        levels = [x.level for x in self.toc]
        _assert_levels_continuous(levels, require_first_one=True)
        return self


def _assert_levels_continuous(levels: list[int], *, require_first_one: bool) -> None:
    if not levels:
        return
    if require_first_one and levels[0] != 1:
        raise ValueError("目录首项 level 须为 1")
    prev = levels[0]
    for lv in levels[1:]:
        if lv > prev + 1:
            raise ValueError("目录层级须连续，不得跳跃加深")
        prev = lv
