"""目录域 LLM 结构化输出 DTO（§7）——Directions / Outline / WordLength。"""

from __future__ import annotations

from typing import Any

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class DirectionItem(_StrictModel):
    # 服务端 chapter_key；兼容历史输出字段 chapter_id
    chapter_key: str = Field(
        min_length=1,
        max_length=64,
        validation_alias=AliasChoices("chapter_key", "chapter_id"),
        serialization_alias="chapter_key",
    )
    title: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=8000)


class DirectionsLlmOutput(_StrictModel):
    """outline.directions 输出根对象。"""

    items: list[DirectionItem] = Field(min_length=1, max_length=3)

    def assert_matches_chapters(
        self,
        expected: list[tuple[str, str]],
    ) -> None:
        """校验 1:1 key/顺序/标题；expected=[(chapter_key, title), ...]。"""
        if len(self.items) != len(expected):
            raise ValueError(
                f"编写方向条数不符：期望 {len(expected)}，实际 {len(self.items)}"
            )
        for idx, (item, (ck, title)) in enumerate(zip(self.items, expected)):
            if item.chapter_key != ck:
                raise ValueError(
                    f"第{idx + 1}项 chapter_key 不符：期望 {ck}，实际 {item.chapter_key}"
                )
            if item.title.strip() != title.strip():
                raise ValueError(
                    f"第{idx + 1}项 title 不符：期望 {title}，实际 {item.title}"
                )


class OutlineNodeLlm(_StrictModel):
    node_key: str = Field(min_length=1, max_length=64)
    parent_key: str | None = None
    title: str = Field(min_length=1, max_length=80)
    level: int = Field(ge=1, le=6)
    # L1 必须回传服务端 chapter_key；子节点可空
    chapter_key: str | None = Field(default=None, max_length=64)
    score_refs: list[str] = Field(default_factory=list, max_length=40)

    @field_validator("parent_key", mode="before")
    @classmethod
    def _empty_parent_to_none(cls, v: Any) -> str | None:
        if v is None:
            return None
        if isinstance(v, str) and not v.strip():
            return None
        return str(v).strip()

    @field_validator("chapter_key", mode="before")
    @classmethod
    def _empty_chapter_key_to_none(cls, v: Any) -> str | None:
        if v is None:
            return None
        if isinstance(v, str) and not v.strip():
            return None
        return str(v).strip()[:64]

    @field_validator("score_refs", mode="before")
    @classmethod
    def _score_refs_list(cls, v: Any) -> list[str]:
        if v is None:
            return []
        if not isinstance(v, list):
            raise ValueError("score_refs 须为字符串数组")
        out: list[str] = []
        for x in v:
            s = str(x).strip()
            if s:
                out.append(s[:64])
        return out


# 与 prompts.outline.node_count_budget 硬顶一致（hi=min(n*22, 220)）。
# 重点章树预算×2 后合并节点常超旧上限 120，校验须放行至预算顶。
OUTLINE_NODES_MAX = 220


class OutlineLlmOutput(_StrictModel):
    """outline.generate / preview 输出根对象。"""

    nodes: list[OutlineNodeLlm] = Field(min_length=1, max_length=OUTLINE_NODES_MAX)

    @model_validator(mode="after")
    def _validate_tree(self) -> OutlineLlmOutput:
        keys: set[str] = set()
        seen_order: list[str] = []
        for idx, node in enumerate(self.nodes):
            if node.node_key in keys:
                raise ValueError(f"重复 node_key：{node.node_key}")
            keys.add(node.node_key)
            if node.parent_key is not None:
                if node.parent_key not in keys or node.parent_key == node.node_key:
                    raise ValueError(
                        f"节点 {node.node_key} 的 parent_key 无效或未先出现：{node.parent_key}"
                    )
                # 父级须在此前出现
                if node.parent_key not in seen_order:
                    raise ValueError(f"parent_key 须先于子节点出现：{node.parent_key}")
                parent = next(n for n in self.nodes if n.node_key == node.parent_key)
                if node.level != parent.level + 1:
                    raise ValueError(
                        f"节点 {node.node_key} level={node.level} 与父级 "
                        f"{parent.level} 不连续"
                    )
            else:
                if node.level != 1:
                    raise ValueError(f"根节点 {node.node_key} 须为 level=1")
            if idx == 0 and node.level != 1:
                raise ValueError("首节点须为一级")
            seen_order.append(node.node_key)
        return self

    def keep_expected_l1_subtrees(
        self,
        expected: list[tuple[str, str]],
    ) -> OutlineLlmOutput:
        """只保留期望一级章及其子树。

        分批 / 单章预览时模型常多吐其他一级章；在严格 key 校验前裁剪，避免误杀整批。
        优先按 chapter_key 匹配，其次按 title，并强制回写服务端 key/title。
        """
        pairs = [(str(k).strip(), str(t).strip()) for k, t in expected if str(k).strip()]
        if not pairs:
            return self

        l1_nodes = [n for n in self.nodes if int(n.level) == 1]
        by_key = {
            (n.chapter_key or "").strip(): n
            for n in l1_nodes
            if (n.chapter_key or "").strip()
        }
        by_title: dict[str, OutlineNodeLlm] = {}
        for n in l1_nodes:
            title = (n.title or "").strip()
            if title and title not in by_title:
                by_title[title] = n

        fixed_roots: list[OutlineNodeLlm] = []
        root_keys: set[str] = set()
        for ck, title in pairs:
            node = by_key.get(ck)
            if node is None and title:
                node = by_title.get(title)
            if node is None:
                raise ValueError(
                    f"目录缺少一级章 chapter_key={ck}"
                    + (f" title={title}" if title else "")
                )
            fixed = node.model_copy(
                update={
                    "chapter_key": ck,
                    "title": title or node.title,
                }
            )
            fixed_roots.append(fixed)
            root_keys.add(fixed.node_key)

        by_nk = {n.node_key: n for n in self.nodes}

        def _under_kept_root(node: OutlineNodeLlm) -> bool:
            cur: OutlineNodeLlm | None = node
            seen: set[str] = set()
            while cur is not None:
                if cur.node_key in root_keys:
                    return True
                if cur.node_key in seen:
                    return False
                seen.add(cur.node_key)
                pk = cur.parent_key
                if not pk:
                    return False
                cur = by_nk.get(pk)
            return False

        fixed_by_nk = {n.node_key: n for n in fixed_roots}
        out: list[OutlineNodeLlm] = []
        for n in self.nodes:
            if n.node_key in fixed_by_nk:
                out.append(fixed_by_nk[n.node_key])
                continue
            if int(n.level) == 1:
                continue
            if _under_kept_root(n):
                out.append(n)
        if not out:
            raise ValueError("裁剪后目录为空")
        return OutlineLlmOutput(nodes=out)

    def trim_to_max_nodes(self, max_nodes: int) -> OutlineLlmOutput:
        """超预算时自深向浅删叶子，保留全部一级章与树连续。"""
        limit = max(1, int(max_nodes))
        if len(self.nodes) <= limit:
            return self
        nodes = list(self.nodes)
        while len(nodes) > limit:
            parent_keys = {n.parent_key for n in nodes if n.parent_key}
            candidates = [
                n
                for n in nodes
                if n.node_key not in parent_keys and int(n.level) > 1
            ]
            if not candidates:
                break
            candidates.sort(key=lambda n: (int(n.level), n.node_key), reverse=True)
            drop = candidates[0].node_key
            nodes = [n for n in nodes if n.node_key != drop]
        return OutlineLlmOutput(nodes=nodes)

    def assert_l1_chapter_keys(
        self,
        expected: list[tuple[str, str]] | set[str] | tuple[str, ...],
    ) -> None:
        """按 L1 出现顺序逐项校验 (chapter_key, title)；禁止仅集合相等的对调。

        兼容旧调用：传入 set/tuple[str] 时仅校验 key 集合（测试过渡）；生产一律传有序列表。
        """
        l1 = [n for n in self.nodes if int(n.level) == 1]
        if not l1:
            raise ValueError("目录缺少一级节点")
        # 有序映射：list[(chapter_key, title)]
        if isinstance(expected, list) and (
            not expected or isinstance(expected[0], tuple)
        ):
            pairs = [(str(k).strip(), str(t).strip()) for k, t in expected if str(k).strip()]
            if len(l1) != len(pairs):
                raise ValueError(
                    f"一级节点数不符：期望 {len(pairs)}，实际 {len(l1)}"
                )
            seen: set[str] = set()
            for idx, (node, (ck, title)) in enumerate(zip(l1, pairs)):
                got_key = (node.chapter_key or "").strip()
                if not got_key:
                    raise ValueError(f"一级节点 {node.node_key} 缺少 chapter_key")
                if got_key in seen:
                    raise ValueError(f"一级节点 chapter_key 重复：{got_key}")
                seen.add(got_key)
                if got_key != ck:
                    raise ValueError(
                        f"第{idx + 1}个一级 chapter_key 不符：期望 {ck}，实际 {got_key}"
                    )
                if (node.title or "").strip() != title:
                    raise ValueError(
                        f"第{idx + 1}个一级 title 不符：期望 {title}，实际 {node.title}"
                    )
            return
        # 兼容：仅集合
        expected_set = {str(x).strip() for x in expected if str(x).strip()}
        got: list[str] = []
        for n in l1:
            ck = (n.chapter_key or "").strip()
            if not ck:
                raise ValueError(f"一级节点 {n.node_key} 缺少 chapter_key")
            got.append(ck)
        if len(got) != len(set(got)):
            raise ValueError("一级节点 chapter_key 重复")
        got_set = set(got)
        if got_set != expected_set:
            missing = sorted(expected_set - got_set)
            extra = sorted(got_set - expected_set)
            raise ValueError(
                "一级 chapter_key 与服务端不一致"
                + (f"；缺失 {missing}" if missing else "")
                + (f"；多余 {extra}" if extra else "")
            )

    def assert_score_refs_allowlist(self, allowlist: set[str]) -> None:
        for node in self.nodes:
            for ref in node.score_refs:
                if ref not in allowlist:
                    raise ValueError(f"非法 score_refs：{ref}")

    def assert_node_budget(self, lo: int, hi: int) -> None:
        n = len(self.nodes)
        if n < lo or n > hi:
            raise ValueError(f"节点数 {n} 不在预算 {lo}–{hi} 内")


class WordLengthItem(_StrictModel):
    node_id: str = Field(min_length=1, max_length=64)
    gear: int
    basis: str = Field(min_length=1, max_length=80)


class WordLengthLlmOutput(_StrictModel):
    items: list[WordLengthItem] = Field(min_length=1, max_length=10)

    def assert_matches_leaves(
        self,
        leaf_ids: list[str],
        *,
        allowed_gears: set[int],
    ) -> None:
        if len(self.items) != len(leaf_ids):
            raise ValueError(
                f"篇幅项数不符：期望 {len(leaf_ids)}，实际 {len(self.items)}"
            )
        for idx, (item, nid) in enumerate(zip(self.items, leaf_ids)):
            if item.node_id != nid:
                raise ValueError(
                    f"第{idx + 1}项 node_id 不符：期望 {nid}，实际 {item.node_id}"
                )
            if item.gear not in allowed_gears:
                raise ValueError(f"非法 gear：{item.gear}")


class AiEditNestedNode(_StrictModel):
    """ai_edit 预览树节点（无 id，前端分配）。"""

    title: str = Field(min_length=1, max_length=80)
    children: list[AiEditNestedNode] = Field(default_factory=list)

    @field_validator("title", mode="before")
    @classmethod
    def _title_strip(cls, v: Any) -> str:
        return str(v or "").strip()

    @field_validator("children", mode="before")
    @classmethod
    def _children_list(cls, v: Any) -> list:
        if v is None:
            return []
        if not isinstance(v, list):
            raise ValueError("children 须为数组")
        return v


AiEditNestedNode.model_rebuild()


class AiEditExpandOutput(_StrictModel):
    """expand：恰好 count 个直接子节点。"""

    nodes: list[AiEditNestedNode] = Field(min_length=1, max_length=20)

    def assert_count(self, count: int) -> None:
        if len(self.nodes) != count:
            raise ValueError(f"expand 须恰好 {count} 个节点，实际 {len(self.nodes)}")


class AiEditOptimizeOutput(_StrictModel):
    """optimize：单一根节点及其完整子树。"""

    nodes: list[AiEditNestedNode] = Field(min_length=1, max_length=1)


class AiEditDifferentiateOutput(_StrictModel):
    """differentiate：一个或多个根（整本一级或子树替换列表）。"""

    nodes: list[AiEditNestedNode] = Field(min_length=1, max_length=80)


def validate_ai_edit_nodes(
    raw_items: list,
    *,
    action: str,
    count: int | None = None,
) -> list[AiEditNestedNode]:
    """将 LLM 数组校验为动作专用 DTO，返回节点列表。"""
    if not isinstance(raw_items, list) or not raw_items:
        raise ValueError("目录编辑结果为空")
    if action == "expand":
        dto = AiEditExpandOutput.model_validate({"nodes": raw_items})
        if count is not None:
            dto.assert_count(int(count))
        return list(dto.nodes)
    if action == "optimize":
        dto = AiEditOptimizeOutput.model_validate({"nodes": raw_items})
        return list(dto.nodes)
    dto = AiEditDifferentiateOutput.model_validate({"nodes": raw_items})
    return list(dto.nodes)
