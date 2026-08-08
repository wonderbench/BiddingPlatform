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

const PARAGRAPH_MODES: ParagraphMode[] = ['plain', 'titled', 'composite'];
const WRITING_STYLES: WritingStyle[] = ['general', 'data', 'concise', 'practical'];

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

/** 宽松解析节点 write_meta（API / session 共用） */
export function parseNodeWriteMeta(raw: unknown): NodeWriteMeta | null {
  if (!raw || typeof raw !== 'object') return null;
  const v = raw as Record<string, unknown>;
  const paragraph_mode = PARAGRAPH_MODES.includes(v.paragraph_mode as ParagraphMode)
    ? (v.paragraph_mode as ParagraphMode)
    : DEFAULT_NODE_WRITE_META.paragraph_mode;
  const writing_style = WRITING_STYLES.includes(v.writing_style as WritingStyle)
    ? (v.writing_style as WritingStyle)
    : DEFAULT_NODE_WRITE_META.writing_style;
  const knowledge_ids = Array.isArray(v.knowledge_ids)
    ? v.knowledge_ids.filter((x): x is string => typeof x === 'string')
    : [];
  return {
    chart: Boolean(v.chart),
    table: Boolean(v.table),
    image: Boolean(v.image),
    paragraph_mode,
    writing_style,
    direction: typeof v.direction === 'string' ? v.direction : '',
    require: typeof v.require === 'string' ? v.require : '',
    knowledge_ids,
  };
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
      const normalized = parseNodeWriteMeta(meta);
      if (normalized) map.set(id, normalized);
      else if (isWriteMeta(meta)) map.set(id, meta);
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

/**
 * 以目录树节点 write_meta 为源播种 Map；session 仅填补库中缺失的节点。
 */
export function seedWriteMetaFromTree(
  nodes: OutlineNodePublic[],
  sessionFallback?: Map<string, NodeWriteMeta>,
): Map<string, NodeWriteMeta> {
  const map = new Map(sessionFallback ?? []);
  const walk = (list: OutlineNodePublic[]) => {
    for (const n of list) {
      const fromNode = parseNodeWriteMeta(n.write_meta);
      if (fromNode) map.set(n.id, fromNode);
      if (n.children?.length) walk(n.children);
    }
  };
  walk(nodes);
  return map;
}

/** 把 Map 中的 write_meta 写回树节点，供 saveOutline 落库 */
export function mergeWriteMetaOntoTree(
  nodes: OutlineNodePublic[],
  metaMap: Map<string, NodeWriteMeta>,
): OutlineNodePublic[] {
  return nodes.map((node) => {
    const meta = metaMap.get(node.id);
    return {
      ...node,
      write_meta: meta ?? node.write_meta ?? null,
      children: node.children?.length
        ? mergeWriteMetaOntoTree(node.children, metaMap)
        : node.children,
    };
  });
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
