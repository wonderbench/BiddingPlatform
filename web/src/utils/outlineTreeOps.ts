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
