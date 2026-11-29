"""章节写作辅助用例：写作助手、文本变换、图片关键词。"""

from __future__ import annotations

from app.domains.admin.logging import record_usage
from app.domains.auth.models import User
from app.domains.chapters.errors import ChapterWriteError
from app.domains.chapters.handlers import (
    _chapter_score_prompt_section,
    _effective_score_refs,
    _l1_outline_node,
    _load_l1_direction_content,
    _load_plan_md,
    _plan_excerpt,
    _slice_plan_for_chapter,
)
from app.domains.chapters.image_keywords import build_image_keywords_rendered, parse_image_keywords
from app.domains.chapters.schemas import (
    ImageKeywordsRequest,
    ImageKeywordsResponse,
    TextTransformRequest,
    TextTransformResponse,
    WriteAssistRequest,
    WriteAssistResponse,
)
from app.domains.chapters.text_transform import build_text_transform_rendered, cap_transform_text
from app.domains.chapters.write_assist import build_write_assist_rendered, cap_assist_text
from app.domains.outline.models import OutlineNode
from app.domains.settings_ai.repository import SettingsAiRepository
from app.integrations.llm import gateway as llm_gateway
from app.integrations.llm.base import LlmError
from app.integrations.llm.credentials import resolve_llm_for_user


class ChapterAssistMixin:
    @staticmethod
    def _node_path_titles(node: OutlineNode, by_id: dict[str, OutlineNode]) -> str:
        parts: list[str] = []
        cur: OutlineNode | None = node
        guard = 0
        while cur is not None and guard < 16:
            parts.append(cur.title)
            cur = by_id.get(cur.parent_id) if cur.parent_id else None
            guard += 1
        parts.reverse()
        return " / ".join(parts)

    def write_assist(
        self,
        user: User,
        project_id: str,
        payload: WriteAssistRequest,
    ) -> WriteAssistResponse:
        """同步 AI 帮写：填段落设置中的方向/要求，非 Job。"""
        self._assert_write_gate(user, project_id)
        flat = self._outline.list_flat(project_id)
        by_id = {n.id: n for n in flat}
        node = by_id.get(payload.outline_node_id)
        if node is None:
            raise ChapterWriteError("目录节点不存在")

        score_refs = _effective_score_refs(node, by_id)
        score_section = _chapter_score_prompt_section(self._db, project_id, score_refs)
        # 帮写只需轻量评分摘录，去掉章节提示标题
        score_snippet = score_section.replace("## 本章须响应的评分点\n", "").strip()
        if len(score_snippet) > 600:
            score_snippet = score_snippet[:600] + "…"

        defaults = SettingsAiRepository(self._db).get_defaults(user.id)
        default_ref = None
        if defaults:
            default_ref = defaults.write_model_ref or defaults.plan_model_ref
        try:
            resolved = resolve_llm_for_user(
                self._db,
                user.id,
                model_ref=None,
                default_ref=default_ref,
            )
        except LlmError as exc:
            raise ChapterWriteError(exc.message) from exc

        from app.domains.plan.chapter_context import (
            ChapterQuery,
            assemble_chapter_context,
            format_chapter_context_compact,
            role_from_project_biz,
        )
        from app.domains.projects.models import Project

        project = self._db.get(Project, project_id)
        path = self._node_path_titles(node, by_id)
        plan_src = _load_plan_md(self._db, project_id)
        biz_role = None
        if project is not None:
            biz_role = role_from_project_biz(
                getattr(project, "biz_type", None),
                getattr(project, "biz_subtype", None),
            )
        l1 = _l1_outline_node(node, by_id)
        chapter_key = None
        l1_direction = ""
        if l1 is not None:
            chapter_key = (getattr(l1, "chapter_key", None) or "").strip() or None
            l1_direction = _load_l1_direction_content(
                self._db,
                project_id,
                l1.title or "",
                chapter_key=chapter_key,
            )
        path_parts = [p.strip() for p in path.split(" / ") if p.strip()]
        ancestor_titles = (
            tuple(path_parts[:-1])
            if path_parts and path_parts[-1] == (node.title or "").strip()
            else tuple(path_parts)
        )
        ctx_pack = assemble_chapter_context(
            self._db,
            ChapterQuery(
                project_id=project_id,
                chapter_key=chapter_key,
                outline_node_id=node.id,
                title=node.title or "",
                ancestor_titles=ancestor_titles,
                l1_direction_md=l1_direction,
                effective_score_refs=tuple(score_refs or ()),
                project_role=biz_role,
                biz_type=getattr(project, "biz_type", None) if project else None,
                biz_subtype=getattr(project, "biz_subtype", None) if project else None,
                biz_detail=getattr(project, "biz_detail", None) if project else None,
            ),
            plan_text=plan_src,
            nodes_map=by_id,
        )
        pack_plan = str(ctx_pack.get("plan_section") or "").strip()
        if pack_plan:
            plan_excerpt = pack_plan
        else:
            plan_excerpt = _slice_plan_for_chapter(plan_src, node.title or "", path)
        eng_compact = format_chapter_context_compact(
            ctx_pack, include_plan_section=False, include_l1_direction=False
        )
        eng_blocks: list[str] = []
        if eng_compact:
            eng_blocks.append(f"【本章工程上下文】\n{eng_compact}")
        if l1_direction:
            clipped = l1_direction if len(l1_direction) <= 800 else l1_direction[:800] + "…"
            eng_blocks.append(f"【一级章编写方向】\n{clipped}")
        if eng_blocks:
            eng_prefix = "\n\n".join(eng_blocks)
            plan_excerpt = f"{eng_prefix}\n\n{plan_excerpt}" if plan_excerpt else eng_prefix
        rendered = build_write_assist_rendered(
            field=payload.field,
            node_title=node.title or "未命名",
            path_titles=path,
            plan_excerpt=plan_excerpt,
            score_snippet=score_snippet,
            hint=payload.hint,
            biz_type=getattr(project, "biz_type", None) if project else None,
            biz_subtype=getattr(project, "biz_subtype", None) if project else None,
            biz_detail=getattr(project, "biz_detail", None) if project else None,
        )
        try:
            llm_out = llm_gateway.chat(
                messages=list(rendered.messages),
                model=resolved.model_id,
                base_url=resolved.base_url,
                api_key=resolved.api_key,
                protocol=resolved.protocol,
                max_tokens=rendered.max_tokens,
                temperature=rendered.temperature,
                timeout_sec=30.0,
            )
        except LlmError as exc:
            record_usage(
                self._db,
                user_id=user.id,
                username=user.username,
                project_id=project_id,
                provider=resolved.model_ref,
                model=resolved.model_id,
                operation=f"write_assist_{payload.field}",
                status="failed",
                error_code="llm_error",
                prompt_key=rendered.key,
                prompt_version=rendered.version,
                rendered_prompt_hash=rendered.prompt_hash,
                input_chars=rendered.input_chars,
                requested_max_tokens=rendered.max_tokens,
                industry_profile=rendered.industry_profile_version,
            )
            self._db.commit()
            raise ChapterWriteError(exc.message) from exc

        if (llm_out.finish_reason or "").strip().lower() == "length":
            raise ChapterWriteError("模型输出被截断，请缩短提示后重试")

        record_usage(
            self._db,
            user_id=user.id,
            username=user.username,
            project_id=project_id,
            provider=resolved.model_ref,
            model=resolved.model_id,
            operation=f"write_assist_{payload.field}",
            prompt_tokens=llm_out.usage.prompt_tokens,
            completion_tokens=llm_out.usage.completion_tokens,
            total_tokens=llm_out.usage.total_tokens,
            status="succeeded",
            prompt_key=rendered.key,
            prompt_version=rendered.version,
            rendered_prompt_hash=rendered.prompt_hash,
            input_chars=rendered.input_chars,
            output_chars=len(llm_out.content or ""),
            requested_max_tokens=rendered.max_tokens,
            finish_reason=llm_out.finish_reason,
            industry_profile=rendered.industry_profile_version,
        )
        self._db.commit()
        text = cap_assist_text(payload.field, llm_out.content)
        if not text:
            raise ChapterWriteError("模型未返回可用文本，请重试或手动填写")
        return WriteAssistResponse(text=text)

    def text_transform(
        self,
        user: User,
        project_id: str,
        payload: TextTransformRequest,
    ) -> TextTransformResponse:
        """同步选区变换：扩写/缩写/改写/总结表，非 Job。"""
        self._assert_write_gate(user, project_id)
        flat = self._outline.list_flat(project_id)
        by_id = {n.id: n for n in flat}
        node = by_id.get(payload.outline_node_id)
        if node is None:
            raise ChapterWriteError("目录节点不存在")

        defaults = SettingsAiRepository(self._db).get_defaults(user.id)
        default_ref = None
        if defaults:
            default_ref = defaults.write_model_ref or defaults.plan_model_ref
        try:
            resolved = resolve_llm_for_user(
                self._db,
                user.id,
                model_ref=None,
                default_ref=default_ref,
            )
        except LlmError as exc:
            raise ChapterWriteError(exc.message) from exc

        from app.domains.projects.models import Project

        project = self._db.get(Project, project_id)
        path = self._node_path_titles(node, by_id)
        rendered = build_text_transform_rendered(
            action=payload.action,
            node_title=node.title or "未命名",
            path_titles=path,
            plan_excerpt=_plan_excerpt(self._db, project_id),
            selected_text=payload.selected_text,
            hint=payload.hint,
            biz_type=getattr(project, "biz_type", None) if project else None,
            biz_subtype=getattr(project, "biz_subtype", None) if project else None,
            biz_detail=getattr(project, "biz_detail", None) if project else None,
        )
        try:
            llm_out = llm_gateway.chat(
                messages=list(rendered.messages),
                model=resolved.model_id,
                base_url=resolved.base_url,
                api_key=resolved.api_key,
                protocol=resolved.protocol,
                max_tokens=rendered.max_tokens,
                temperature=rendered.temperature,
                timeout_sec=30.0,
            )
        except LlmError as exc:
            record_usage(
                self._db,
                user_id=user.id,
                username=user.username,
                project_id=project_id,
                provider=resolved.model_ref,
                model=resolved.model_id,
                operation=f"text_transform_{payload.action}",
                status="failed",
                error_code="llm_error",
                prompt_key=rendered.key,
                prompt_version=rendered.version,
                rendered_prompt_hash=rendered.prompt_hash,
                input_chars=rendered.input_chars,
                requested_max_tokens=rendered.max_tokens,
                industry_profile=rendered.industry_profile_version,
            )
            self._db.commit()
            raise ChapterWriteError(exc.message) from exc

        if (llm_out.finish_reason or "").strip().lower() == "length":
            raise ChapterWriteError("模型输出被截断，请缩小选区后重试")

        record_usage(
            self._db,
            user_id=user.id,
            username=user.username,
            project_id=project_id,
            provider=resolved.model_ref,
            model=resolved.model_id,
            operation=f"text_transform_{payload.action}",
            prompt_tokens=llm_out.usage.prompt_tokens,
            completion_tokens=llm_out.usage.completion_tokens,
            total_tokens=llm_out.usage.total_tokens,
            status="succeeded",
            prompt_key=rendered.key,
            prompt_version=rendered.version,
            rendered_prompt_hash=rendered.prompt_hash,
            input_chars=rendered.input_chars,
            output_chars=len(llm_out.content or ""),
            requested_max_tokens=rendered.max_tokens,
            finish_reason=llm_out.finish_reason,
            industry_profile=rendered.industry_profile_version,
        )
        self._db.commit()
        text = cap_transform_text(payload.action, llm_out.content)
        if not text:
            raise ChapterWriteError("模型未返回可用文本，请重试或手动编辑")
        return TextTransformResponse(text=text)

    def image_keywords(
        self,
        user: User,
        project_id: str,
        payload: ImageKeywordsRequest,
    ) -> ImageKeywordsResponse:
        """同步生成插图检索关键词（非 Job），供 Step4 图库面板使用。"""
        self._assert_write_gate(user, project_id)
        flat = self._outline.list_flat(project_id)
        by_id = {n.id: n for n in flat}
        node = by_id.get(payload.outline_node_id)
        if node is None:
            raise ChapterWriteError("目录节点不存在")

        excerpt = (payload.content_excerpt or "").strip()
        if not excerpt:
            chapter = self._chapters.get_by_outline_node(project_id, node.id)
            if chapter and (chapter.content_md or "").strip():
                excerpt = chapter.content_md.strip()

        defaults = SettingsAiRepository(self._db).get_defaults(user.id)
        default_ref = None
        if defaults:
            default_ref = defaults.write_model_ref or defaults.plan_model_ref
        try:
            resolved = resolve_llm_for_user(
                self._db,
                user.id,
                model_ref=None,
                default_ref=default_ref,
            )
        except LlmError as exc:
            raise ChapterWriteError(exc.message) from exc

        rendered = build_image_keywords_rendered(
            node_title=node.title or "未命名",
            path_titles=self._node_path_titles(node, by_id),
            content_excerpt=excerpt,
        )
        try:
            from app.integrations.llm.structured_chat import chat_structured

            # 插图关键词为 JSON 对象；正文撰写等自由文本走 gateway.chat
            llm_out = chat_structured(
                messages=list(rendered.messages),
                model=resolved.model_id,
                base_url=resolved.base_url,
                api_key=resolved.api_key,
                protocol=resolved.protocol,
                max_tokens=rendered.max_tokens,
                temperature=rendered.temperature,
                timeout_sec=30.0,
                want_json=True,
                disable_thinking=True,
            )
        except LlmError as exc:
            record_usage(
                self._db,
                user_id=user.id,
                username=user.username,
                project_id=project_id,
                provider=resolved.model_ref,
                model=resolved.model_id,
                operation="image_keywords",
                status="failed",
                error_code="llm_error",
                prompt_key=rendered.key,
                prompt_version=rendered.version,
                rendered_prompt_hash=rendered.prompt_hash,
                input_chars=rendered.input_chars,
                requested_max_tokens=rendered.max_tokens,
            )
            self._db.commit()
            raise ChapterWriteError(exc.message) from exc

        record_usage(
            self._db,
            user_id=user.id,
            username=user.username,
            project_id=project_id,
            provider=resolved.model_ref,
            model=resolved.model_id,
            operation="image_keywords",
            prompt_tokens=llm_out.usage.prompt_tokens,
            completion_tokens=llm_out.usage.completion_tokens,
            total_tokens=llm_out.usage.total_tokens,
            reasoning_tokens=llm_out.usage.reasoning_tokens,
            status="succeeded",
            prompt_key=rendered.key,
            prompt_version=rendered.version,
            rendered_prompt_hash=rendered.prompt_hash,
            input_chars=rendered.input_chars,
            output_chars=len(llm_out.content or ""),
            requested_max_tokens=rendered.max_tokens,
            finish_reason=llm_out.finish_reason,
        )
        self._db.commit()
        try:
            keywords = parse_image_keywords(llm_out.content)
        except LlmError as exc:
            raise ChapterWriteError(exc.message) from exc
        if not keywords:
            raise ChapterWriteError("模型未返回可用关键词，请重试")
        return ImageKeywordsResponse(keywords=keywords)
