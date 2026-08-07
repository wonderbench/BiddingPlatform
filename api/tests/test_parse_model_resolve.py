"""模型档解析：目标型号存在 / 缺失回退 flash。"""

from __future__ import annotations

from types import SimpleNamespace

from app.domains.parse.enums import (
    EXPERT_MODEL_ID,
    FALLBACK_MODEL_ID,
    FLAGSHIP_MODEL_ID,
    ParseModelTier,
)
from app.domains.parse.service import resolve_parse_model_selection


class _FakeRepo:
    def __init__(self, mapping: dict[str, str], default_ref: str | None = None) -> None:
        self._mapping = mapping
        self._default = default_ref

    def find_model_ref_by_model_id(self, _user_id: str, model_id: str) -> str | None:
        return self._mapping.get(model_id)

    def get_defaults(self, _user_id: str):
        if not self._default:
            return None
        return SimpleNamespace(plan_model_ref=self._default, write_model_ref=None)


def test_resolve_standard_hits_flash(monkeypatch) -> None:
    repo = _FakeRepo({FALLBACK_MODEL_ID: "p:flash"})
    monkeypatch.setattr(
        "app.domains.parse.service.SettingsAiRepository",
        lambda _db: repo,
    )
    ref, meta = resolve_parse_model_selection(None, "u1", ParseModelTier.STANDARD)
    assert ref == "p:flash"
    assert meta["model_id_requested"] == FALLBACK_MODEL_ID
    assert meta["model_id_resolved"] == FALLBACK_MODEL_ID
    assert "model_fallback" not in meta


def test_resolve_flagship_hits_pro_when_configured(monkeypatch) -> None:
    repo = _FakeRepo(
        {
            FALLBACK_MODEL_ID: "p:flash",
            FLAGSHIP_MODEL_ID: "p:pro",
        }
    )
    monkeypatch.setattr(
        "app.domains.parse.service.SettingsAiRepository",
        lambda _db: repo,
    )
    ref, meta = resolve_parse_model_selection(None, "u1", ParseModelTier.FLAGSHIP)
    assert ref == "p:pro"
    assert meta["model_id_requested"] == FLAGSHIP_MODEL_ID
    assert meta["model_id_resolved"] == FLAGSHIP_MODEL_ID
    assert "model_fallback" not in meta


def test_resolve_falls_back_when_tier_model_missing(monkeypatch) -> None:
    # 库中只有 flash：旗舰/专家映射目标缺失 → 回退 flash
    repo = _FakeRepo({FALLBACK_MODEL_ID: "p:flash"})
    monkeypatch.setattr(
        "app.domains.parse.service.SettingsAiRepository",
        lambda _db: repo,
    )
    ref, meta = resolve_parse_model_selection(None, "u1", ParseModelTier.FLAGSHIP)
    assert ref == "p:flash"
    assert meta["model_id_requested"] == FLAGSHIP_MODEL_ID
    assert meta["model_id_resolved"] == FALLBACK_MODEL_ID
    assert meta["model_fallback"] == f"{FLAGSHIP_MODEL_ID}->{FALLBACK_MODEL_ID}"

    ref2, meta2 = resolve_parse_model_selection(None, "u1", ParseModelTier.EXPERT)
    assert ref2 == "p:flash"
    assert meta2["model_id_requested"] == EXPERT_MODEL_ID
    assert meta2["model_id_resolved"] == FALLBACK_MODEL_ID
    assert meta2["model_fallback"] == f"{EXPERT_MODEL_ID}->{FALLBACK_MODEL_ID}"
