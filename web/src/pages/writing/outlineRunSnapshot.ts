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
  seq: number;
  stage: 'directions' | 'tree' | 'alloc' | null;
  directions: OutlineDraftDirection[];
  nodes: OutlineDraftNode[];
  score_coverage?: number | null;
  scheme_coverage?: number | null;
  leaf_inherited_coverage?: number | null;
  coverage_hint?: string | null;
  unmapped_score_ids?: string[] | null;
  unpublished?: boolean;
};

function asRecord(v: unknown): Record<string, unknown> | null {
  return v && typeof v === 'object' && !Array.isArray(v) ? (v as Record<string, unknown>) : null;
}

function parseScoreRefs(n: Record<string, unknown>): string[] | null {
  if (Array.isArray(n.score_refs)) {
    return n.score_refs.filter((x): x is string => typeof x === 'string');
  }
  const raw = n.score_refs_json;
  if (typeof raw === 'string' && raw.trim()) {
    try {
      const parsed = JSON.parse(raw) as unknown;
      if (Array.isArray(parsed)) {
        return parsed.filter((x): x is string => typeof x === 'string');
      }
    } catch {
      /* ignore */
    }
  }
  return null;
}

/** 方向正文摘要：取前 2–3 行非空文本。 */
export function directionSummary(contentMd: string, maxLines = 3, maxChars = 120): string {
  const lines = (contentMd || '')
    .split(/\r?\n/)
    .map((l) => l.replace(/^#+\s*/, '').trim())
    .filter(Boolean);
  if (!lines.length) return '';
  const joined = lines.slice(0, maxLines).join(' ');
  return joined.length > maxChars ? `${joined.slice(0, maxChars)}…` : joined;
}

export function readOutlineRunSnapshot(
  result: unknown,
  opts?: { minSeq?: number },
): OutlineRunSnapshot {
  const r = asRecord(result) ?? {};
  const seqRaw = r.snapshot_seq;
  const seq = typeof seqRaw === 'number' && seqRaw >= 0 ? seqRaw : 0;
  if (opts?.minSeq != null && seq > 0 && seq < opts.minSeq) {
    // 乱序旧包：返回空增量，由调用方保留已有预览
    return {
      seq,
      stage: null,
      directions: [],
      nodes: [],
    };
  }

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
    const stableId = String(n.node_key || n.id || `draft-node-${i}`);
    const parentRaw = n.parent_key ?? n.parent_id;
    flat.push({
      id: stableId,
      parent_id: parentRaw == null || parentRaw === '' ? null : String(parentRaw),
      title,
      level: typeof n.level === 'number' ? n.level : 1,
      sort: typeof n.sort === 'number' ? n.sort : i,
      score_refs: parseScoreRefs(n),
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

  const report = asRecord(r.coverage_report);
  const hint =
    typeof report?.hint === 'string'
      ? report.hint
      : typeof r.coverage_hint === 'string'
        ? r.coverage_hint
        : null;

  const schemeRaw = report?.scheme_coverage ?? r.scheme_coverage;
  const unmappedRaw = report?.unmapped_score_ids ?? r.unmapped_score_ids;
  const unmapped_score_ids = Array.isArray(unmappedRaw)
    ? unmappedRaw.filter((x): x is string => typeof x === 'string' && Boolean(x.trim()))
    : null;

  return {
    run_id: typeof r.run_id === 'string' ? r.run_id : undefined,
    seq,
    stage,
    directions,
    nodes: roots,
    score_coverage: typeof r.score_coverage === 'number' ? r.score_coverage : null,
    scheme_coverage: typeof schemeRaw === 'number' ? schemeRaw : null,
    leaf_inherited_coverage:
      typeof r.leaf_inherited_coverage === 'number' ? r.leaf_inherited_coverage : null,
    coverage_hint: hint,
    unmapped_score_ids,
    unpublished: Boolean(r.partial) || Boolean(r.unpublished_preview),
  };
}
