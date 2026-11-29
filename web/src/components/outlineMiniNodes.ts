import type { OutlineAiPreviewNode, OutlineNodePublic } from '../api/client';

export type MiniNode = {
  id: string;
  title: string;
  level: number;
  children?: MiniNode[];
};

export function toMiniNodes(nodes: OutlineNodePublic[]): MiniNode[] {
  return nodes.map((n) => ({
    id: n.id,
    title: n.title,
    level: n.level,
    children: n.children?.length ? toMiniNodes(n.children) : undefined,
  }));
}

export function previewToMini(nodes: OutlineAiPreviewNode[], baseLevel = 1): MiniNode[] {
  return nodes.map((n, idx) => {
    const level = n.level ?? baseLevel;
    return {
      id: `p-${idx}-${n.title}`,
      title: n.title,
      level,
      children: n.children?.length ? previewToMini(n.children, level + 1) : undefined,
    };
  });
}
