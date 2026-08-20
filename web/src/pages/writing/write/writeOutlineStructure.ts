import {
  flattenOutlineNodes,
  listChapters,
  saveOutline,
  type ChapterPublic,
  type OutlineNodePublic,
} from '../../../api/client';
import { moveOutlineNode } from '../../../utils/outlineTreeOps';

export async function persistOutlineTree(
  projectId: string,
  tree: OutlineNodePublic[],
  expectedRevision: number,
): Promise<{ nodes: OutlineNodePublic[]; chapters: ChapterPublic[]; revision: number }> {
  const outline = await saveOutline(projectId, {
    nodes: flattenOutlineNodes(tree),
    expected_revision: expectedRevision,
  });
  const data = await listChapters(projectId);
  return { nodes: outline.nodes, chapters: data.chapters, revision: outline.revision ?? expectedRevision };
}

function findSiblingContext(
  nodes: OutlineNodePublic[],
  id: string,
): { siblings: OutlineNodePublic[]; index: number } | null {
  const index = nodes.findIndex((n) => n.id === id);
  if (index >= 0) return { siblings: nodes, index };
  for (const node of nodes) {
    if (node.children?.length) {
      const found = findSiblingContext(node.children, id);
      if (found) return found;
    }
  }
  return null;
}

/** 同级上移/下移，边界时返回原树 */
export function moveOutlineSibling(
  tree: OutlineNodePublic[],
  nodeId: string,
  dir: 'up' | 'down',
): OutlineNodePublic[] {
  const ctx = findSiblingContext(tree, nodeId);
  if (!ctx) return tree;
  const { siblings, index } = ctx;
  if (dir === 'up' && index > 0) {
    return moveOutlineNode(tree, nodeId, siblings[index - 1].id, 'before');
  }
  if (dir === 'down' && index < siblings.length - 1) {
    return moveOutlineNode(tree, nodeId, siblings[index + 1].id, 'after');
  }
  return tree;
}
