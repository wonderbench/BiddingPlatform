"""目录树生成 Job 处理器（gen_outline，含分批并行）。"""

from __future__ import annotations

import json
import time
from concurrent.futures import as_completed, ThreadPoolExecutor

from sqlalchemy.orm import Session
from app.domains.jobs.models import Job
from app.domains.jobs.fencing import ExecutionClaim
from app.domains.plan.context import format_directions_block, load_catalog_basis
from app.domains.plan.prompt_inputs import build_outline_prompt_inputs
from app.domains.outline.llm_schemas import OutlineLlmOutput
from app.domains.outline.repository import OutlineRepository
from app.domains.outline.stream_peek import peek_preview_items
from app.domains.outline.tree import nodes_from_llm_items, nodes_from_outline_dto
from app.domains.settings_ai.repository import SettingsAiRepository
from app.domains.admin.logging import record_usage
from app.domains.auth.models import User
from app.integrations.llm.base import LlmCancelled, LlmError, LlmResult, LlmUsage
from app.integrations.llm.credentials import resolve_llm_for_user
from app.integrations.llm.json_util import extract_and_validate_object, reject_if_finish_length
from app.domains.outline.basis_coverage import assert_basis_chapter_coverage
from app.integrations.llm.prompts import RenderedPrompt, resolve_job_prompt_snapshot
from app.integrations.llm.prompts.base import PromptVersionUnavailableError
from app.integrations.llm.prompts.outline import (
    allocate_batch_node_budgets,
    is_priority_direction_chapter,
    node_count_budget,
    render_outline_generate,
)
from app.integrations.llm.structured_chat import chat_structured_stream

from app.domains.outline.handlers.common import (
    _biz_from_snapshot,
    _checkpoint,
    _effective_payload,
    _llm_job_parallelism,
    _make_job_id_abort,
    _make_stream_abort,
    _raise_if_cancelled,
    _read_job_result_dict,
    logger,
    OutlineJobError,
)
from app.domains.outline.handlers.drafts import (
    _apply_l1_chapter_keys_from_allowlist,
    _direction_key_title_pairs,
    _draft_nodes_as_merged_raw,
    _filter_merged_raw_for_l1_titles,
    _l1_titles_from_merged_raw,
    _node_to_draft,
)
from app.domains.outline.handlers.tree_support import (
    _collect_direction_rows,
    _invoke_outline_batch_llm,
    _load_plan_catalog,
    _parse_outline_nodes,
    _publish_outline_nodes,
    _record_finish_length_failure,
)


def handle_gen_outline(
    db: Session,
    job: Job,
    claim: ExecutionClaim,
    *,
    publish: bool = True,
    prompt_snapshot_override: dict | None = None,
    draft_directions: list[dict] | None = None,
) -> dict:
    project_id = job.project_id
    user_id = job.user_id
    if not project_id:
        raise OutlineJobError("Job 缺少 project_id")
    if not user_id:
        raise OutlineJobError("Job 缺少 user_id")

    payload = json.loads(job.payload_json or "{}")
    effective = _effective_payload(payload, prompt_snapshot_override)
    try:
        snapshot = resolve_job_prompt_snapshot(effective, "outline.generate")
    except PromptVersionUnavailableError as exc:
        raise OutlineJobError(exc.message) from exc
    model_ref_override = payload.get("model_ref")

    defaults = SettingsAiRepository(db).get_defaults(user_id)
    default_ref = defaults.write_model_ref if defaults else None
    if not default_ref and defaults:
        default_ref = defaults.plan_model_ref

    try:
        resolved = resolve_llm_for_user(
            db,
            user_id,
            model_ref=model_ref_override,
            default_ref=default_ref,
        )
    except LlmError as exc:
        raise OutlineJobError(exc.message) from exc

    plan_text, catalog_style, catalog_level, catalog_chapters = _load_plan_catalog(db, project_id)
    basis_mode, catalog = load_catalog_basis(db, project_id)
    repo = OutlineRepository(db)
    dir_rows_for_batch = _collect_direction_rows(db, repo, project_id, draft_directions)
    dir_triples = [
        (
            (getattr(d, "chapter_key", None) or "").strip(),
            d.title,
            d.content_md or "",
        )
        for d in dir_rows_for_batch
        if (d.title or "").strip()
    ]
    expected_l1 = _direction_key_title_pairs(dir_rows_for_batch)
    directions_block: str | None = None
    if dir_triples:
        directions_block = format_directions_block(dir_triples)
    outline_inputs = build_outline_prompt_inputs(
        db,
        project_id,
        plan_text=plan_text,
        directions_block=directions_block,
        catalog_chapters=catalog_chapters,
        direction_chapters=dir_triples or None,
    )
    biz_type, biz_subtype, biz_detail = _biz_from_snapshot(snapshot, outline_inputs.biz)
    # 多章一律分批：每批小而稳，降低 finish_length；单章仍走整树
    top_chapters = catalog_chapters or outline_inputs.catalog_lines or []
    use_batches = len(top_chapters) > 1
    # 批预算分母与权重均按 top_chapters，避免与 chapter_count 漂移错位
    n_top = len(top_chapters)
    lo, hi = node_count_budget(n_top if n_top > 0 else outline_inputs.chapter_count)
    batch_weights = [
        2 if is_priority_direction_chapter(str(ch)) else 1 for ch in top_chapters
    ]
    batch_budgets = (
        allocate_batch_node_budgets(n_top, batch_weights) if use_batches else []
    )

    def _truncate_ctx(text: str, limit: int) -> str:
        body = text or ""
        if len(body) <= limit:
            return body
        return body[:limit] + "…"

    def _render_for_scope(
        scope: str,
        chapter_slice: list[str] | None = None,
        *,
        node_count_min: int | None = None,
        node_count_max: int | None = None,
        directions_override: str | None = None,
        plan_excerpt_override: str | None = None,
        score_catalog_override: str | None = None,
        hard_facts_override: str | None = None,
    ) -> RenderedPrompt:
        basis_text = outline_inputs.catalog_basis
        if chapter_slice:
            basis_text = "目录依据（本批）：\n" + "\n".join(f"- {c}" for c in chapter_slice)
        n = len(chapter_slice) if chapter_slice else outline_inputs.chapter_count
        return render_outline_generate(
            catalog_basis=basis_text,
            directions=(
                directions_override
                if directions_override is not None
                else outline_inputs.directions
            ),
            plan_excerpt=(
                plan_excerpt_override
                if plan_excerpt_override is not None
                else outline_inputs.plan_excerpt
            ),
            score_catalog=(
                score_catalog_override
                if score_catalog_override is not None
                else outline_inputs.score_catalog
            ),
            hard_facts=(
                hard_facts_override
                if hard_facts_override is not None
                else outline_inputs.hard_facts
            ),
            basis_mode=outline_inputs.basis_mode if (outline_inputs.basis_mode == "score" or catalog) else "score",
            catalog_style=catalog_style or "通用",
            target_depth=catalog_level if catalog_level is not None else 4,
            chapter_count=max(1, n),
            node_count_min=node_count_min,
            node_count_max=node_count_max,
            scope_mode=scope,
            biz_type=biz_type,
            biz_subtype=biz_subtype,
            biz_detail=biz_detail,
            version=snapshot.version,
        )

    rendered = _render_for_scope("整树")
    if outline_inputs.context_truncated:
        from dataclasses import replace

        rendered = replace(rendered, context_truncated=True)
    chat_messages = list(rendered.messages)

    last_node_n = 0
    last_commit_at = 0.0

    def _on_outline_delta(accumulated: str) -> None:
        """流式只推进度与 draft_nodes 检查点；正式目录仅在成功 + fencing 后 replace_all。"""
        nonlocal last_node_n, last_commit_at
        items = peek_preview_items(accumulated)
        if not items:
            return
        now = time.monotonic()
        try:
            nodes = nodes_from_llm_items(project_id, items, repo.dumps_score_refs)
        except LlmError:
            return
        if len(nodes) <= last_node_n and (now - last_commit_at) < 0.4:
            return
        last_node_n = len(nodes)
        last_commit_at = now
        titles = [n.title for n in nodes[:12]]
        _checkpoint(
            db,
            job,
            claim,
            stream="outline_tree",
            node_count=last_node_n,
            preview_titles=titles,
            draft_nodes=[_node_to_draft(n) for n in nodes],
        )

    llm_out = None
    try:
        if use_batches:
            # 分批：每批一级章生成子树，再合并；节点预算按全树比例切分
            # Job 重试：回填已覆盖一级章的子树，避免整树重跑
            prior_draft_nodes = _read_job_result_dict(job).get("draft_nodes")
            prior_merged = _draft_nodes_as_merged_raw(
                prior_draft_nodes if isinstance(prior_draft_nodes, list) else []
            )
            covered = _l1_titles_from_merged_raw(prior_merged)
            top_set = {str(c).strip() for c in top_chapters if str(c).strip()}
            seed_titles = covered & top_set
            merged_raw: list[dict] = _filter_merged_raw_for_l1_titles(prior_merged, seed_titles)
            total_prompt = 0
            total_completion = 0
            total_reasoning = 0
            last_finish = None
            batch_rendered = rendered
            if seed_titles:
                logger.info(
                    "outline batch resume skip chapters=%s project=%s",
                    sorted(seed_titles),
                    project_id,
                )

            def _merge_batch_llm_out(
                *,
                idx: int,
                ch: str,
                b_hi: int,
                batch_out: LlmResult,
                batch_rendered_local: RenderedPrompt,
            ) -> None:
                """主线程：校验 / 按一级章原序合并 / 检查点。"""
                nonlocal total_prompt, total_completion, total_reasoning, last_finish
                nonlocal batch_rendered, llm_out
                llm_out = batch_out
                batch_rendered = batch_rendered_local
                try:
                    reject_if_finish_length(batch_out, kind="目录")
                except LlmError as exc:
                    _record_finish_length_failure(db, job, resolved, batch_out, batch_rendered_local)
                    raise OutlineJobError(exc.message, retryable=False) from exc
                total_prompt += batch_out.usage.prompt_tokens or 0
                total_completion += batch_out.usage.completion_tokens or 0
                total_reasoning += batch_out.usage.reasoning_tokens or 0
                last_finish = batch_out.finish_reason
                dto = extract_and_validate_object(
                    batch_out.content or "", model=OutlineLlmOutput, kind="目录"
                )
                dto.assert_score_refs_allowlist(outline_inputs.score_allowlist)
                batch_expected = [
                    (
                        (getattr(d, "chapter_key", None) or "").strip(),
                        (d.title or "").strip(),
                    )
                    for d in dir_rows_for_batch
                    if (d.title or "").strip() == str(ch).strip()
                    and (getattr(d, "chapter_key", None) or "").strip()
                ]
                if batch_expected:
                    try:
                        # 模型常把整树多章一次吐出；先裁到本批一级章再校验
                        dto = dto.keep_expected_l1_subtrees(batch_expected)
                        dto.assert_l1_chapter_keys(batch_expected)
                    except ValueError as exc:
                        raise OutlineJobError(str(exc), retryable=True) from exc
                # 单批超预算：裁深叶子，避免合并后全局爆表并触发无意义重试
                if len(dto.nodes) > b_hi:
                    dto = dto.trim_to_max_nodes(b_hi)
                # 批次内 key 加前缀防冲突
                prefix = str(ch)[:12]
                for n in dto.nodes:
                    merged_raw.append(
                        {
                            "node_key": f"{prefix}:{n.node_key}",
                            "parent_key": (
                                f"{prefix}:{n.parent_key}" if n.parent_key else None
                            ),
                            "title": n.title,
                            "level": n.level,
                            "chapter_key": n.chapter_key,
                            "score_refs": list(n.score_refs),
                        }
                    )
                # 分批路径也写 draft，避免右侧一直「等待目录预览」
                try:
                    partial_dto = OutlineLlmOutput.model_validate({"nodes": merged_raw})
                    partial_nodes = nodes_from_outline_dto(
                        project_id, partial_dto, repo.dumps_score_refs
                    )
                    _checkpoint(
                        db,
                        job,
                        claim,
                        stream="outline_tree",
                        node_count=len(partial_nodes),
                        draft_nodes=[_node_to_draft(n) for n in partial_nodes],
                        phase="outline_batch",
                        batch_index=idx + 1,
                        batch_total=len(top_chapters),
                    )
                except Exception:  # noqa: BLE001 — 预览检查点失败不阻断正式合并
                    logger.exception(
                        "outline batch checkpoint failed job=%s batch=%s",
                        job.id,
                        idx + 1,
                    )

            def _assemble_batch_item(idx: int, ch: object) -> dict:
                """主线程装配单章分批 prompt（不发起 HTTP）。"""
                b_lo, b_hi = batch_budgets[idx]
                matched_dirs = [
                    (
                        (getattr(d, "chapter_key", None) or "").strip(),
                        d.title,
                        d.content_md or "",
                    )
                    for d in dir_rows_for_batch
                    if (d.title or "").strip() == str(ch).strip()
                ]
                batch_directions = (
                    format_directions_block(matched_dirs) if matched_dirs else ""
                )
                matched_key = matched_dirs[0][0] if matched_dirs else ""
                matched_md = matched_dirs[0][2] if matched_dirs else ""
                # 分批注入章级上下文包，避免共用 plan[:2000]
                batch_inputs = build_outline_prompt_inputs(
                    db,
                    project_id,
                    plan_text=plan_text,
                    directions_block=batch_directions or None,
                    catalog_chapters=catalog_chapters,
                    chapter_title=str(ch),
                    chapter_key=matched_key or None,
                    l1_direction_md=matched_md,
                )
                rendered_batch = _render_for_scope(
                    f"仅本章一级「{ch}」：只输出 1 个 level=1 节点及其子树，禁止输出其他一级章",
                    [ch],
                    node_count_min=b_lo,
                    node_count_max=b_hi,
                    directions_override=batch_directions,
                    plan_excerpt_override=_truncate_ctx(batch_inputs.plan_excerpt, 1200),
                    score_catalog_override=_truncate_ctx(
                        batch_inputs.score_catalog or outline_inputs.score_catalog, 2000
                    ),
                    hard_facts_override=_truncate_ctx(batch_inputs.hard_facts, 1500),
                )
                return {
                    "idx": idx,
                    "ch": ch,
                    "b_hi": b_hi,
                    "rendered": rendered_batch,
                }

            # 并行装配：跳过 resume 已覆盖章，其余主线程组 prompt
            prepared: list[dict] = []
            for idx, ch in enumerate(top_chapters):
                ch_title = str(ch).strip()
                if ch_title and ch_title in seed_titles:
                    continue
                prepared.append(_assemble_batch_item(idx, ch))

            parallelism = _llm_job_parallelism()
            use_parallel = parallelism > 1 and len(prepared) > 1

            if use_parallel:
                logger.info(
                    "outline batch parallel chapters=%s workers=%s project=%s",
                    len(prepared),
                    parallelism,
                    project_id,
                )
                abort_fn = _make_job_id_abort(job.id)
                results_by_prep: dict[int, LlmResult] = {}
                next_merge = 0
                pool = ThreadPoolExecutor(max_workers=parallelism)
                try:
                    futures = {
                        pool.submit(
                            _invoke_outline_batch_llm,
                            rendered=item["rendered"],
                            resolved=resolved,
                            should_abort=abort_fn,
                        ): prep_i
                        for prep_i, item in enumerate(prepared)
                    }
                    for fut in as_completed(futures):
                        _raise_if_cancelled(db, job)
                        prep_i = futures[fut]
                        try:
                            results_by_prep[prep_i] = fut.result()
                        except LlmCancelled as exc:
                            raise OutlineJobError("用户取消", retryable=True) from exc
                        # 按一级章原序有序合并（prepared 已按 top_chapters 顺序）
                        while next_merge in results_by_prep:
                            item = prepared[next_merge]
                            _merge_batch_llm_out(
                                idx=item["idx"],
                                ch=str(item["ch"]),
                                b_hi=item["b_hi"],
                                batch_out=results_by_prep[next_merge],
                                batch_rendered_local=item["rendered"],
                            )
                            next_merge += 1
                finally:
                    # 取消尚未开始的 HTTP，避免用户取消后仍烧付费额度
                    pool.shutdown(wait=True, cancel_futures=True)
            else:
                for item in prepared:
                    _raise_if_cancelled(db, job)
                    batch_out = chat_structured_stream(
                        messages=list(item["rendered"].messages),
                        model=resolved.model_id,
                        base_url=resolved.base_url,
                        api_key=resolved.api_key,
                        protocol=resolved.protocol,
                        temperature=item["rendered"].temperature,
                        max_tokens=item["rendered"].max_tokens,
                        should_abort=_make_stream_abort(db, job),
                        want_json=True,
                        disable_thinking=True,
                    )
                    _merge_batch_llm_out(
                        idx=item["idx"],
                        ch=str(item["ch"]),
                        b_hi=item["b_hi"],
                        batch_out=batch_out,
                        batch_rendered_local=item["rendered"],
                    )

            raw = json.dumps({"nodes": merged_raw}, ensure_ascii=False)
            llm_out = LlmResult(
                content=raw,
                usage=LlmUsage(
                    prompt_tokens=total_prompt,
                    completion_tokens=total_completion,
                    total_tokens=total_prompt + total_completion,
                    reasoning_tokens=total_reasoning,
                ),
                finish_reason=last_finish,
            )
            # 末批 RenderedPrompt 供计量；若全跳过则仍为进入循环前的整树 rendered
            rendered = batch_rendered
        else:
            llm_out = chat_structured_stream(
                messages=chat_messages,
                model=resolved.model_id,
                base_url=resolved.base_url,
                api_key=resolved.api_key,
                protocol=resolved.protocol,
                temperature=rendered.temperature,
                max_tokens=rendered.max_tokens,
                on_delta=_on_outline_delta,
                should_abort=_make_stream_abort(db, job),
                want_json=True,
                disable_thinking=True,
            )
            raw = llm_out.content
    except LlmCancelled as exc:
        raise OutlineJobError("用户取消", retryable=True) from exc
    except LlmError as exc:
        actor = db.get(User, user_id)
        usage = getattr(llm_out, "usage", None) if llm_out is not None else None
        is_truncated = "截断不完整" in (exc.message or "")
        record_usage(
            db,
            user_id=user_id,
            username=actor.username if actor else None,
            project_id=project_id,
            job_id=job.id,
            provider=resolved.model_ref,
            model=resolved.model_id,
            operation="gen_outline",
            status="failed",
            error_code="finish_length" if is_truncated else "llm_error",
            prompt_tokens=getattr(usage, "prompt_tokens", 0) or 0,
            completion_tokens=getattr(usage, "completion_tokens", 0) or 0,
            total_tokens=getattr(usage, "total_tokens", 0) or 0,
            reasoning_tokens=getattr(usage, "reasoning_tokens", 0) or 0,
            prompt_key=rendered.key,
            prompt_version=rendered.version,
            rendered_prompt_hash=rendered.prompt_hash,
            input_chars=rendered.input_chars,
            requested_max_tokens=rendered.max_tokens,
            finish_reason=getattr(llm_out, "finish_reason", None) if llm_out else None,
            context_truncated=rendered.context_truncated,
        )
        raise OutlineJobError(exc.message, retryable=not is_truncated) from exc

    actor = db.get(User, user_id)
    validation_status = "passed"
    if not use_batches:
        try:
            reject_if_finish_length(llm_out, kind="目录")
        except LlmError as exc:
            _record_finish_length_failure(db, job, resolved, llm_out, rendered)
            raise OutlineJobError(exc.message, retryable=False) from exc
    try:
        nodes, validation_status = _parse_outline_nodes(
            raw,
            project_id=project_id,
            repo=repo,
            outline_inputs=outline_inputs,
            expected_l1=expected_l1,
            use_batches=use_batches,
            lo=lo,
            hi=hi,
        )
    except OutlineJobError:
        record_usage(
            db,
            user_id=user_id,
            username=actor.username if actor else None,
            project_id=project_id,
            job_id=job.id,
            provider=resolved.model_ref,
            model=resolved.model_id,
            operation="gen_outline",
            status="failed",
            error_code="validation",
            prompt_tokens=getattr(getattr(llm_out, "usage", None), "prompt_tokens", 0) or 0,
            completion_tokens=getattr(getattr(llm_out, "usage", None), "completion_tokens", 0) or 0,
            total_tokens=getattr(getattr(llm_out, "usage", None), "total_tokens", 0) or 0,
            reasoning_tokens=getattr(getattr(llm_out, "usage", None), "reasoning_tokens", 0) or 0,
            prompt_key=rendered.key,
            prompt_version=rendered.version,
            rendered_prompt_hash=rendered.prompt_hash,
            finish_reason=getattr(llm_out, "finish_reason", None),
            validation_status="failed",
        )
        raise

    record_usage(
        db,
        user_id=user_id,
        username=actor.username if actor else None,
        project_id=project_id,
        job_id=job.id,
        provider=resolved.model_ref,
        model=resolved.model_id,
        operation="gen_outline",
        prompt_tokens=llm_out.usage.prompt_tokens,
        completion_tokens=llm_out.usage.completion_tokens,
        total_tokens=llm_out.usage.total_tokens,
        reasoning_tokens=llm_out.usage.reasoning_tokens,
        status="succeeded",
        duration_ms=getattr(llm_out, "duration_ms", None),
        ttft_ms=getattr(llm_out, "ttft_ms", None),
        prompt_key=rendered.key,
        prompt_version=rendered.version,
        rendered_prompt_hash=rendered.prompt_hash,
        input_chars=rendered.input_chars,
        output_chars=len(raw or ""),
        requested_max_tokens=rendered.max_tokens,
        finish_reason=llm_out.finish_reason,
        context_truncated=rendered.context_truncated,
        retries=getattr(llm_out, "retries", None),
        validation_status=validation_status,
        industry_profile=rendered.industry_profile_version,
    )

    # 非 score 模式：一级标题必须覆盖目录依据章（硬门禁，落库前）
    try:
        assert_basis_chapter_coverage(
            nodes,
            basis_mode=basis_mode,
            catalog_chapters=catalog_chapters or catalog,
        )
    except ValueError as exc:
        raise OutlineJobError(str(exc)) from exc

    # L1 必须携带服务端 chapter_key，禁止标题/顺序猜绑（无方向时跳过）
    if expected_l1:
        _apply_l1_chapter_keys_from_allowlist(nodes, expected_l1)

    draft_node_dicts = [_node_to_draft(n) for n in nodes]
    _checkpoint(
        db,
        job,
        claim,
        stream="outline_tree",
        draft_nodes=draft_node_dicts,
        node_count=len(nodes),
        phase="tree_ready",
    )

    result: dict = {
        "project_id": project_id,
        "node_count": len(nodes),
        "model_ref": resolved.model_ref,
        "basis_mode": basis_mode,
        "prompt_key": rendered.key,
        "prompt_version": rendered.version,
        "prompt_hash": rendered.prompt_hash,
        "draft_nodes": draft_node_dicts,
    }
    if snapshot.resolved_at_execution:
        result["resolved_at_execution"] = True

    if not publish:
        return result

    _publish_outline_nodes(db, job, claim, repo, project_id, nodes)

    from app.domains.outline.score_coverage import compute_score_coverage

    coverage = compute_score_coverage(db, project_id)
    result.update(coverage.to_dict())
    result["formal_published"] = True
    return result
