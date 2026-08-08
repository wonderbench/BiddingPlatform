import type { OutlineNodePublic } from '../api/client';

export function countLeaves(nodes: OutlineNodePublic[]): number {
  let n = 0;
  for (const node of nodes) {
    if (!node.children?.length) n += 1;
    else n += countLeaves(node.children);
  }
  return n;
}

/** 收集子树内全部叶子 id（自身为叶则仅含自身） */
export function collectLeafIds(node: OutlineNodePublic): string[] {
  if (!node.children?.length) return [node.id];
  return node.children.flatMap((c) => collectLeafIds(c));
}

/** 深度优先收集全部叶子节点 */
export function collectLeafNodes(nodes: OutlineNodePublic[]): OutlineNodePublic[] {
  const out: OutlineNodePublic[] = [];
  for (const node of nodes) {
    if (!node.children?.length) out.push(node);
    else out.push(...collectLeafNodes(node.children));
  }
  return out;
}

/** 正文去空白字数（中文稿 P0 口径；与页数换算同源） */
export function countContentChars(md: string | null | undefined): number {
  return (md ?? '').replace(/\s+/g, '').length;
}

export function findOutlineNode(
  nodes: OutlineNodePublic[],
  id: string,
): OutlineNodePublic | null {
  for (const node of nodes) {
    if (node.id === id) return node;
    if (node.children?.length) {
      const found = findOutlineNode(node.children, id);
      if (found) return found;
    }
  }
  return null;
}

export function formatOutlineText(nodes: OutlineNodePublic[], depth = 0): string {
  const lines: string[] = [];
  const pad = '  '.repeat(depth);
  for (const node of nodes) {
    lines.push(`${pad}${node.title}`);
    if (node.children?.length) {
      lines.push(formatOutlineText(node.children, depth + 1));
    }
  }
  return lines.join('\n');
}

export function addChildNode(
  nodes: OutlineNodePublic[],
  parentId: string,
): OutlineNodePublic[] {
  return nodes.map((node) => {
    if (node.id === parentId) {
      const children = node.children ?? [];
      const level = Math.min(node.level + 1, 6);
      const child: OutlineNodePublic = {
        id: crypto.randomUUID(),
        title: '新节点',
        level,
        parent_id: parentId,
        target_words: 1200,
        sort: children.length,
        children: [],
      };
      return { ...node, children: [...children, child] };
    }
    if (node.children?.length) {
      return { ...node, children: addChildNode(node.children, parentId) };
    }
    return node;
  });
}

/** 在指定节点后插入同级节点（level / parent 与目标一致）。 */
export function addSiblingAfter(
  nodes: OutlineNodePublic[],
  targetId: string,
): OutlineNodePublic[] {
  const out: OutlineNodePublic[] = [];
  let inserted = false;
  for (const node of nodes) {
    out.push(
      node.children?.length
        ? { ...node, children: addSiblingAfter(node.children, targetId) }
        : node,
    );
    if (node.id === targetId) {
      const sibling: OutlineNodePublic = {
        id: crypto.randomUUID(),
        title: '新节点',
        level: node.level,
        parent_id: node.parent_id,
        target_words: 1200,
        sort: (node.sort ?? 0) + 1,
        children: [],
      };
      out.push(sibling);
      inserted = true;
    }
  }
  if (inserted) {
    return out.map((n, i) => ({ ...n, sort: i }));
  }
  return out;
}

/** LLM 预览节点（无 id，应用前由前端分配）。 */
export type OutlinePreviewNode = {
  title: string;
  level?: number;
  children?: OutlinePreviewNode[];
  sort?: number;
};

export function assignIdsToPreview(
  nodes: OutlinePreviewNode[],
  parentId: string | null,
  baseLevel: number,
): OutlineNodePublic[] {
  const level = Math.max(1, Math.min(6, baseLevel));
  return nodes.map((node, idx) => {
    const id = crypto.randomUUID();
    const nodeLevel = Math.max(1, Math.min(6, node.level ?? level));
    return {
      id,
      parent_id: parentId,
      title: String(node.title || '').trim() || '新节点',
      level: nodeLevel,
      target_words: 1200,
      sort: node.sort ?? idx,
      children: assignIdsToPreview(node.children ?? [], id, nodeLevel + 1),
    };
  });
}

/** 优化：保留 id，替换标题与子树。 */
export function replaceNodeSubtree(
  tree: OutlineNodePublic[],
  nodeId: string,
  nextNode: OutlineNodePublic,
): OutlineNodePublic[] {
  return tree.map((node) => {
    if (node.id === nodeId) {
      const children = (nextNode.children ?? []).map((c, i) => ({
        ...c,
        parent_id: nodeId,
        sort: i,
      }));
      return { ...node, title: nextNode.title, children };
    }
    if (node.children?.length) {
      return { ...node, children: replaceNodeSubtree(node.children, nodeId, nextNode) };
    }
    return node;
  });
}

export function replaceChildren(
  tree: OutlineNodePublic[],
  nodeId: string,
  children: OutlineNodePublic[],
): OutlineNodePublic[] {
  return tree.map((node) => {
    if (node.id === nodeId) {
      return {
        ...node,
        children: children.map((c, i) => ({ ...c, parent_id: nodeId, sort: i })),
      };
    }
    if (node.children?.length) {
      return { ...node, children: replaceChildren(node.children, nodeId, children) };
    }
    return node;
  });
}

export function insertSiblingsAfter(
  tree: OutlineNodePublic[],
  nodeId: string,
  siblings: OutlineNodePublic[],
): OutlineNodePublic[] {
  const out: OutlineNodePublic[] = [];
  let inserted = false;
  for (const node of tree) {
    out.push(
      node.children?.length
        ? { ...node, children: insertSiblingsAfter(node.children, nodeId, siblings) }
        : node,
    );
    if (node.id === nodeId) {
      for (const s of siblings) {
        out.push({
          ...s,
          parent_id: node.parent_id,
          level: node.level,
        });
      }
      inserted = true;
    }
  }
  if (inserted) {
    return out.map((n, i) => ({ ...n, sort: i }));
  }
  return out;
}

export function appendChildren(
  tree: OutlineNodePublic[],
  nodeId: string,
  children: OutlineNodePublic[],
): OutlineNodePublic[] {
  return tree.map((node) => {
    if (node.id === nodeId) {
      const existing = node.children ?? [];
      const appended = children.map((c, i) => ({
        ...c,
        parent_id: nodeId,
        level: Math.min(6, node.level + 1),
        sort: existing.length + i,
      }));
      return { ...node, children: [...existing, ...appended] };
    }
    if (node.children?.length) {
      return { ...node, children: appendChildren(node.children, nodeId, children) };
    }
    return node;
  });
}

/** 收集需展开的父节点 id（含自身）。 */
export function collectAncestorKeys(
  tree: OutlineNodePublic[],
  targetId: string,
  trail: string[] = [],
): string[] | null {
  for (const node of tree) {
    const next = [...trail, node.id];
    if (node.id === targetId) return next;
    if (node.children?.length) {
      const found = collectAncestorKeys(node.children, targetId, next);
      if (found) return found;
    }
  }
  return null;
}

export function removeNode(
  nodes: OutlineNodePublic[],
  id: string,
): OutlineNodePublic[] {
  return nodes
    .filter((node) => node.id !== id)
    .map((node) =>
      node.children?.length
        ? { ...node, children: removeNode(node.children, id) }
        : node,
    );
}

export function nodeHasDescendants(nodes: OutlineNodePublic[], id: string): boolean {
  const node = findOutlineNode(nodes, id);
  return Boolean(node?.children?.length);
}

export type OutlineDropPosition = 'before' | 'after' | 'inside';

function normalizeOutlineTree(
  nodes: OutlineNodePublic[],
  parentId: string | null,
  level: number,
): OutlineNodePublic[] {
  const capped = Math.max(1, Math.min(6, level));
  return nodes.map((node, idx) => ({
    ...node,
    parent_id: parentId,
    level: capped,
    sort: idx,
    children: node.children?.length
      ? normalizeOutlineTree(node.children, node.id, capped + 1)
      : [],
  }));
}

function extractOutlineNode(
  nodes: OutlineNodePublic[],
  id: string,
): { next: OutlineNodePublic[]; extracted: OutlineNodePublic | null } {
  const next: OutlineNodePublic[] = [];
  let extracted: OutlineNodePublic | null = null;
  for (const node of nodes) {
    if (node.id === id) {
      extracted = node;
      continue;
    }
    if (node.children?.length) {
      const res = extractOutlineNode(node.children, id);
      if (res.extracted) extracted = res.extracted;
      next.push({ ...node, children: res.next });
    } else {
      next.push(node);
    }
  }
  return { next, extracted };
}

function isUnderNode(root: OutlineNodePublic, id: string): boolean {
  for (const child of root.children ?? []) {
    if (child.id === id || isUnderNode(child, id)) return true;
  }
  return false;
}

function insertOutlineNode(
  nodes: OutlineNodePublic[],
  dropId: string,
  moving: OutlineNodePublic,
  position: OutlineDropPosition,
): OutlineNodePublic[] | null {
  if (position === 'inside') {
    let hit = false;
    const mapped = nodes.map((node) => {
      if (node.id === dropId) {
        hit = true;
        const children = [...(node.children ?? []), moving];
        return { ...node, children };
      }
      if (node.children?.length) {
        const kids = insertOutlineNode(node.children, dropId, moving, position);
        if (kids) {
          hit = true;
          return { ...node, children: kids };
        }
      }
      return node;
    });
    return hit ? mapped : null;
  }

  const idx = nodes.findIndex((n) => n.id === dropId);
  if (idx >= 0) {
    const out = [...nodes];
    out.splice(position === 'before' ? idx : idx + 1, 0, moving);
    return out;
  }

  let hit = false;
  const mapped = nodes.map((node) => {
    if (!node.children?.length) return node;
    const kids = insertOutlineNode(node.children, dropId, moving, position);
    if (kids) {
      hit = true;
      return { ...node, children: kids };
    }
    return node;
  });
  return hit ? mapped : null;
}

/**
 * 拖拽重排目录节点：支持同级前后插入，或拖入目标节点下作为子节点。
 * 禁止拖到自身或其子孙下；落位后重算 parent/level/sort。
 */
export function moveOutlineNode(
  nodes: OutlineNodePublic[],
  dragId: string,
  dropId: string,
  position: OutlineDropPosition,
): OutlineNodePublic[] {
  if (!dragId || !dropId || dragId === dropId) return nodes;

  const dragNode = findOutlineNode(nodes, dragId);
  const dropNode = findOutlineNode(nodes, dropId);
  if (!dragNode || !dropNode) return nodes;
  if (isUnderNode(dragNode, dropId)) return nodes;
  if (position === 'inside' && dropNode.level >= 6) return nodes;

  const { next, extracted } = extractOutlineNode(nodes, dragId);
  if (!extracted) return nodes;

  const inserted = insertOutlineNode(next, dropId, extracted, position);
  if (!inserted) return nodes;
  return normalizeOutlineTree(inserted, null, 1);
}
