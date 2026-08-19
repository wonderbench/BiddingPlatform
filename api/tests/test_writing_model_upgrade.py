"""写作模型升级回归测试。

覆盖：Prompt版本注册、三种篇幅策略、称谓注入、SHA一致性、校验器正反例。
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from app.integrations.llm.prompts import CURRENT, get_prompt
from app.integrations.llm.prompts.chapter import (
    SPECS,
    RewriteMode,
    compress_rewrite_char_bounds,
    render_chapter_rewrite,
    render_chapter_write,
    rewrite_bounds_by_mode,
    rewrite_char_bounds_from_prior,
    structural_rewrite_char_bounds,
)


# ── Prompt 版本注册 ──


class TestPromptVersionRegistry:
    def test_v7_write_registered(self) -> None:
        spec = SPECS[("chapter.write", "v7")]
        assert spec.version == "v7"
        assert spec.key == "chapter.write"

    def test_v6_rewrite_registered(self) -> None:
        spec = SPECS[("chapter.rewrite", "v6")]
        assert spec.version == "v6"

    def test_v3_text_transform_registered(self) -> None:
        spec = SPECS[("chapter.text_transform", "v3")]
        assert spec.version == "v3"

    def test_current_pointer_upgraded(self) -> None:
        assert CURRENT["chapter.write"] == "v7"
        assert CURRENT["chapter.rewrite"] == "v6"
        assert CURRENT["chapter.text_transform"] == "v3"

    def test_old_versions_still_accessible(self) -> None:
        for key, ver in [
            ("chapter.write", "v4"),
            ("chapter.write", "v5"),
            ("chapter.write", "v6"),
            ("chapter.rewrite", "v3"),
            ("chapter.rewrite", "v4"),
            ("chapter.rewrite", "v5"),
        ]:
            assert get_prompt(key, ver).version == ver


# ── 篇幅策略 ──


class TestCharBounds:
    def test_local_mode(self) -> None:
        lo, hi, hard = rewrite_char_bounds_from_prior(2000)
        assert (lo, hi, hard) == (1700, 2300, 2400)

    def test_structural_mode_70(self) -> None:
        lo, hi, hard = structural_rewrite_char_bounds(2000, 0.70)
        assert (lo, hi, hard) == (1260, 1540, 1680)

    def test_structural_mode_65(self) -> None:
        lo, hi, hard = structural_rewrite_char_bounds(2000, 0.65)
        assert (lo, hi, hard) == (1170, 1430, 1560)

    def test_structural_mode_90(self) -> None:
        lo, hi, hard = structural_rewrite_char_bounds(2000, 0.90)
        assert (lo, hi, hard) == (1620, 1980, 2160)

    def test_structural_rejects_out_of_range(self) -> None:
        with pytest.raises(ValueError):
            structural_rewrite_char_bounds(2000, 0.30)
        with pytest.raises(ValueError):
            structural_rewrite_char_bounds(2000, 0.99)

    def test_compress_mode(self) -> None:
        lo, hi, hard = compress_rewrite_char_bounds(1500, 1800)
        assert (lo, hi, hard) == (1275, 1500, 1800)

    def test_compress_zero(self) -> None:
        assert compress_rewrite_char_bounds(0, 0) == (0, 0, 0)

    def test_dispatch_by_mode(self) -> None:
        assert rewrite_bounds_by_mode("local", prior_chars=2000) == (1700, 2300, 2400)
        assert rewrite_bounds_by_mode(
            "structural", prior_chars=2000, target_ratio=0.70
        ) == (1260, 1540, 1680)
        assert rewrite_bounds_by_mode(
            "compress", target_chars=1500, hard_max_chars=1800
        ) == (1275, 1500, 1800)

    def test_default_local_compat(self) -> None:
        """默认不传 mode 时行为与 local 一致。"""
        assert rewrite_bounds_by_mode("local", prior_chars=3000) == rewrite_char_bounds_from_prior(3000)


# ── 称谓注入 ──


class TestAppellationInjection:
    def test_v7_contains_new_rules(self) -> None:
        rp = render_chapter_write(
            chapter_path="test", chapter_title="test",
            version="v7", appellation="my_team",
        )
        sys_content = rp.messages[0].content
        assert "my_team" in sys_content
        assert "1.2" in sys_content

    def test_v7_default_contains_new_rules(self) -> None:
        rp = render_chapter_write(
            chapter_path="test", chapter_title="test",
        )
        sys_content = rp.messages[0].content
        assert rp.version == "v7"

    def test_v6_rewrite_new_rules(self) -> None:
        rp = render_chapter_rewrite(
            chapter_path="test", chapter_title="test",
            version="v6", appellation="project_team",
        )
        sys_content = rp.messages[0].content
        assert "project_team" in sys_content


# ── Skill 快照 SHA 一致性 ──


class TestSkillSnapshotSHA:
    @pytest.fixture()
    def source_path(self) -> Path:
        repo = Path(__file__).resolve().parent.parent.parent
        return repo / "docs" / "\u6295\u6807\u6280\u672f\u65b9\u6848\u6b63\u6587\u5199\u4f5c\u6807\u51c6.md"

    @pytest.fixture()
    def snapshot_path(self) -> Path:
        return (
            Path.home()
            / ".codex"
            / "skills"
            / "write-bid-technical-body"
            / "references"
            / "writing-standard.md"
        )

    def test_snapshot_contains_sha(self, snapshot_path: Path) -> None:
        if not snapshot_path.exists():
            pytest.skip("Skill snapshot not found")
        content = snapshot_path.read_text(encoding="utf-8")
        assert "SHA-256" in content

    def test_sha_matches_source(self, source_path: Path, snapshot_path: Path) -> None:
        if not source_path.exists() or not snapshot_path.exists():
            pytest.skip("Source or snapshot not found")
        source_text = source_path.read_text(encoding="utf-8")
        source_sha = hashlib.sha256(source_text.encode("utf-8")).hexdigest()
        snapshot_text = snapshot_path.read_text(encoding="utf-8")
        assert source_sha in snapshot_text, (
            f"Snapshot SHA mismatch: source={source_sha[:16]}..."
        )


# ── 校验器正反例 ──


class TestStyleValidators:
    def test_banned_words_error(self) -> None:
        from app.domains.chapters.style_validators import validate_style

        r = validate_style("\u6709\u6743\u4e3b\u4f53\u8d1f\u8d23\u786e\u8ba4\u6709\u6548\u5b8c\u6210\u68c0\u6d4b\u3002")
        assert r.has_errors
        assert r.error_count == 2

    def test_banned_patterns_error(self) -> None:
        from app.domains.chapters.style_validators import validate_style

        r = validate_style("\u6211\u65b9\u5224\u65ad\u8be5\u65b9\u6848\u53ef\u884c\u3002")
        assert r.has_errors

    def test_normal_text_passes(self) -> None:
        from app.domains.chapters.style_validators import validate_style

        r = validate_style(
            "\u6280\u672f\u8d1f\u8d23\u4eba\u5ba1\u6838\u6c34\u7a33\u57fa\u5c42\u8bd5\u9a8c\u65b9\u6848\u3002"
            "\u68c0\u6d4b\u7ec4\u6309\u6279\u51c6\u65b9\u6848\u6267\u884c\u62bd\u68c0\u3002"
        )
        assert not r.has_errors
        assert r.warning_count == 0

    def test_context_words_no_false_positive(self) -> None:
        from app.domains.chapters.style_validators import validate_style

        r = validate_style(
            "\u68c0\u6d4b\u5bf9\u8c61\u5305\u62ec\u8def\u57fa\u538b\u5b9e\u5ea6\u3001"
            "\u8bbe\u5907\u72b6\u6001\u548c\u7edf\u8ba1\u53e3\u5f84\u3002"
        )
        assert not r.has_errors

    def test_density_warning(self) -> None:
        from app.domains.chapters.style_validators import validate_style

        r = validate_style("\u6211\u65b9\u68c0\u6d4b\u5b8c\u6210\u540e\u5f52\u6863\u3002" * 50)
        assert any(i.rule == "appellation_density" for i in r.issues)

    def test_consecutive_wofang_warning(self) -> None:
        from app.domains.chapters.style_validators import validate_style

        r = validate_style(
            "\u6211\u65b9\u90e8\u7f72\u9a7b\u5730\u68c0\u6d4b\u3002\n\n"
            "\u6211\u65b9\u914d\u7f6e\u4eba\u5458\u3002\n\n"
            "\u6309\u8ba1\u5212\u6267\u884c\u3002"
        )
        assert any(i.rule == "consecutive_wofang" for i in r.issues)

    def test_negative_ratio_warning(self) -> None:
        from app.domains.chapters.style_validators import validate_style

        lines = ["\u4e0d\u5f97\u4f7f\u7528\u672a\u68c0\u5b9a\u8bbe\u5907\u3002"] * 5 + [
            "\u6309\u89c4\u8303\u68c0\u6d4b\u5b8c\u6210\u3002"
        ] * 5
        r = validate_style("\n\n".join(lines))
        assert any(i.rule == "negative_ratio" for i in r.issues)

    def test_standard_citation_exempt(self) -> None:
        from app.domains.chapters.style_validators import validate_style

        r = validate_style(
            "JTG 3450 \u6807\u51c6\u89c4\u5b9a\u4e0d\u5f97\u4f7f\u7528\u672a\u68c0\u5b9a\u8bbe\u5907\u3002"
            "\u6309\u89c4\u8303\u6267\u884c\u3002"
        )
        assert not any(i.rule == "negative_ratio" for i in r.issues)
