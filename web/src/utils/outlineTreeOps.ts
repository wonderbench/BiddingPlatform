import type { OutlineNodePublic } from '../api/client';

export function countLeaves(nodes: OutlineNodePublic[]): number {
  let n = 0;
  for (const node of nodes) {
    if (!node.children?.length) n += 1;
    else n += countLeaves(node.children);
  }
  return n;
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
