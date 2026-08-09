/** 从 Job.result 累计快照解析未发布预览（与正式表分离）。 */

export type OutlineDraftDirection = {
  id: string;
  title: string;
  content_md: string;
  sort: number;
};

export type OutlineDraftNode = {
  id: string;
  parent_id: string | null;
  title: string;
  level: number;
  sort: number;
  score_refs?: string[] | null;
  children?: OutlineDraftNode[];
};

export type OutlineRunSnapshot = {
  run_id?: string;
  seq?: number;
  stage: 'directions' | 'tree' | 'alloc' | null;
  directions: OutlineDraftDirection[];
  nodes: OutlineDraftNode[];
  score_coverage?: number | null;
  scheme_coverage?: number | null;
};

function asRecord(v: unknown): Record<string, unknown> | null {
  return v && typeof v === 'object' && !Array.isArray(v) ? (v as Record<string, unknown>) : null;
}

export function readOutlineRunSnapshot(result: unknown): OutlineRunSnapshot {
  const r = asRecord(result) ?? {};
  const stageRaw = r.pipeline_stage ?? r.stage;
  const stage =
    stageRaw === 'directions' || stageRaw === 'tree' || stageRaw === 'alloc' ? stageRaw : null;

  const dirsRaw = Array.isArray(r.draft_directions) ? r.draft_directions : [];
  const directions: OutlineDraftDirection[] = [];
  for (let i = 0; i < dirsRaw.length; i += 1) {
    const d = asRecord(dirsRaw[i]);
    if (!d) continue;
    const title = String(d.title || '').trim();
    if (!title) continue;
    directions.push({
      id: String(d.id || `draft-dir-${i}`),
      title,
      content_md: String(d.content_md || ''),
      sort: typeof d.sort === 'number' ? d.sort : i,
    });
  }
  directions.sort((a, b) => a.sort - b.sort);

  const nodesRaw = Array.isArray(r.draft_nodes) ? r.draft_nodes : [];
  const flat: OutlineDraftNode[] = [];
  for (let i = 0; i < nodesRaw.length; i += 1) {
    const n = asRecord(nodesRaw[i]);
    if (!n) continue;
    const title = String(n.title || '').trim();
    if (!title) continue;
    flat.push({
      id: String(n.id || `draft-node-${i}`),
      parent_id: n.parent_id == null || n.parent_id === '' ? null : String(n.parent_id),
      title,
      level: typeof n.level === 'number' ? n.level : 1,
      sort: typeof n.sort === 'number' ? n.sort : i,
      score_refs: Array.isArray(n.score_refs) ? (n.score_refs as string[]) : null,
      children: [],
    });
  }
  flat.sort((a, b) => a.sort - b.sort || a.level - b.level);
  const byId = new Map(flat.map((n) => [n.id, n]));
  const roots: OutlineDraftNode[] = [];
  for (const n of flat) {
    if (n.parent_id && byId.has(n.parent_id)) {
      byId.get(n.parent_id)!.children!.push(n);
    } else {
      roots.push(n);
    }
  }

  const score =
    typeof r.score_coverage === 'number'
      ? r.score_coverage
      : typeof r.scheme_coverage === 'number'
        ? null
        : null;
  const scheme = typeof r.scheme_coverage === 'number' ? r.scheme_coverage : null;

  return {
    stage,
    directions,
    nodes: roots,
    score_coverage: typeof r.score_coverage === 'number' ? r.score_coverage : score,
    scheme_coverage: scheme,
  };
}
