import type { OutlineNodePublic } from '../../../api/client';

export type ParagraphMode = 'plain' | 'titled' | 'composite';
export type WritingStyle = 'general' | 'data' | 'concise' | 'practical';

export type NodeWriteMeta = {
  chart: boolean;
  table: boolean;
  image: boolean;
  paragraph_mode: ParagraphMode;
  writing_style: WritingStyle;
  direction: string;
  require: string;
  knowledge_ids: string[];
};

export const SEGMENT_WORD_OPTIONS = [
  300, 600, 900, 1200, 1800, 2700, 3600, 4500, 5400, 6300, 7200, 8100, 9000, 9900,
] as const;

export const DEFAULT_NODE_WRITE_META: NodeWriteMeta = {
  chart: false,
  table: false,
  image: false,
  paragraph_mode: 'plain',
  writing_style: 'general',
  direction: '',
  require: '',
  knowledge_ids: [],
};

function storageKey(projectId: string): string {
  return `bp:write-meta:${projectId}`;
}

function isWriteMeta(value: unknown): value is NodeWriteMeta {
  if (!value || typeof value !== 'object') return false;
  const v = value as Record<string, unknown>;
  return (
    typeof v.chart === 'boolean' &&
    typeof v.table === 'boolean' &&
    typeof v.image === 'boolean' &&
    typeof v.paragraph_mode === 'string' &&
    typeof v.writing_style === 'string' &&
    typeof v.direction === 'string' &&
    typeof v.require === 'string' &&
    Array.isArray(v.knowledge_ids)
  );
}

/** 从 sessionStorage 读取节点写作元数据（无库字段时的会话级缓存） */
export function loadWriteMetaMap(projectId: string): Map<string, NodeWriteMeta> {
  const map = new Map<string, NodeWriteMeta>();
  if (!projectId || typeof sessionStorage === 'undefined') return map;
  try {
    const raw = sessionStorage.getItem(storageKey(projectId));
    if (!raw) return map;
    const parsed = JSON.parse(raw) as Record<string, unknown>;
    for (const [id, meta] of Object.entries(parsed)) {
      if (isWriteMeta(meta)) map.set(id, meta);
    }
  } catch {
    /* 损坏缓存忽略 */
  }
  return map;
}

export function saveWriteMetaMap(projectId: string, map: Map<string, NodeWriteMeta>): void {
  if (!projectId || typeof sessionStorage === 'undefined') return;
  const obj: Record<string, NodeWriteMeta> = {};
  map.forEach((meta, id) => {
    obj[id] = meta;
  });
  sessionStorage.setItem(storageKey(projectId), JSON.stringify(obj));
}

export function snapSegmentWords(value: number): number {
  if (!Number.isFinite(value) || value <= 0) return 1200;
  let best: number = SEGMENT_WORD_OPTIONS[0];
  let bestDiff = Math.abs(value - best);
  for (const opt of SEGMENT_WORD_OPTIONS) {
    const diff = Math.abs(value - opt);
    if (diff < bestDiff) {
      best = opt;
      bestDiff = diff;
    }
  }
  return best;
}

export function updateNodeInTree(
  nodes: OutlineNodePublic[],
  nodeId: string,
  patch: Partial<Pick<OutlineNodePublic, 'title' | 'target_words'>>,
): OutlineNodePublic[] {
  return nodes.map((node) => {
    if (node.id === nodeId) return { ...node, ...patch };
    if (node.children?.length) {
      return { ...node, children: updateNodeInTree(node.children, nodeId, patch) };
    }
    return node;
  });
}

/** 枝保存：改枝标题，并把字数/元数据目标落到全部子孙叶子 */
export function applyBranchSettingsToLeaves(
  nodes: OutlineNodePublic[],
  branchId: string,
  title: string,
  targetWords: number,
): OutlineNodePublic[] {
  return nodes.map((node) => {
    if (node.id === branchId) {
      return {
        ...node,
        title,
        children: patchDescendantLeaves(node.children ?? [], targetWords),
      };
    }
    if (node.children?.length) {
      return {
        ...node,
        children: applyBranchSettingsToLeaves(node.children, branchId, title, targetWords),
      };
    }
    return node;
  });
}

function patchDescendantLeaves(
  nodes: OutlineNodePublic[],
  targetWords: number,
): OutlineNodePublic[] {
  return nodes.map((node) => {
    if (!node.children?.length) {
      return { ...node, target_words: targetWords };
    }
    return { ...node, children: patchDescendantLeaves(node.children, targetWords) };
  });
}

export function collectDescendantLeafIds(node: OutlineNodePublic): string[] {
  if (!node.children?.length) return [node.id];
  return node.children.flatMap((c) => collectDescendantLeafIds(c));
}
