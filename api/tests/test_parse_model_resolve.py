"""模型档解析：目标型号存在 / 缺失回退 flash。"""

from __future__ import annotations

from types import SimpleNamespace

from app.domains.parse.enums import ParseModelTier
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


def test_resolve_hits_configured_model(monkeypatch) -> None:
    repo = _FakeRepo({"deepseek-v4-flash": "p:flash"})
    monkeypatch.setattr(
        "app.domains.parse.service.SettingsAiRepository",
        lambda _db: repo,
    )
    ref, meta = resolve_parse_model_selection(None, "u1", ParseModelTier.FLAGSHIP)
    assert ref == "p:flash"
    assert meta["model_id_resolved"] == "deepseek-v4-flash"
    assert "model_fallback" not in meta


def test_resolve_falls_back_when_tier_model_missing(monkeypatch) -> None:
    # 模拟映射表指向 pro，但库中只有 flash
    monkeypatch.setitem(
        __import__("app.domains.parse.enums", fromlist=["PARSE_MODEL_TIER_MODEL_IDS"]).PARSE_MODEL_TIER_MODEL_IDS,
        "flagship",
        "deepseek-v4-pro",
    )
    # service 模块已 import 了 dict 引用，直接改同一对象
    from app.domains.parse import service as svc

    svc.PARSE_MODEL_TIER_MODEL_IDS["flagship"] = "deepseek-v4-pro"
    repo = _FakeRepo({"deepseek-v4-flash": "p:flash"})
    monkeypatch.setattr(
        "app.domains.parse.service.SettingsAiRepository",
        lambda _db: repo,
    )
    try:
        ref, meta = resolve_parse_model_selection(None, "u1", "flagship")
        assert ref == "p:flash"
        assert meta["model_id_requested"] == "deepseek-v4-pro"
        assert meta["model_id_resolved"] == "deepseek-v4-flash"
        assert meta["model_fallback"] == "deepseek-v4-pro->deepseek-v4-flash"
    finally:
        svc.PARSE_MODEL_TIER_MODEL_IDS["flagship"] = "deepseek-v4-flash"
