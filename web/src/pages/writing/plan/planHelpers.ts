import {
  getParseResult,
  pollJobUntilDone,
  waitJobTerminalViaSse,
  type BoqItem,
  type PlanPublic,
} from '../../../api/client';
import { coerceScoreItems, type ScoreItem } from '../../../utils/scoreItems';

export const PLAN_POLL_MS = 250;
const PLAN_PROGRESS_PLACEHOLDERS = new Set([
  '正在生成规划结构…',
  '（正在生成结构化规划章节…）',
]);

/** 失败/未发布草稿时，须有实质正文才可进目录 */
export function isSubstantialPlanContent(text: string): boolean {
  const t = text.trim();
  if (t.length <= 50) return false;
  if (PLAN_PROGRESS_PLACEHOLDERS.has(t)) return false;
  for (const p of PLAN_PROGRESS_PLACEHOLDERS) {
    if (t.startsWith(p)) return false;
  }
  return true;
}

export type PlanViewMode = 'preview' | 'edit';

/** 进页加载三态：仅 not_found 允许自动开流，failed 禁止误触发付费生成 */
export type PlanLoadResult =
  | { status: 'loaded'; plan: PlanPublic }
  | { status: 'not_found' }
  | { status: 'failed' };

export function planDisplayContent(plan: PlanPublic): string {
  return plan.generating || plan.unpublished_draft
    ? plan.draft_preview || plan.content_md || ''
    : plan.content_md || '';
}

export async function sha256Hex(text: string): Promise<string> {
  const data = new TextEncoder().encode(text);
  const hash = await crypto.subtle.digest('SHA-256', data);
  return Array.from(new Uint8Array(hash))
    .map((b) => b.toString(16).padStart(2, '0'))
    .join('');
}

function asStringList(raw: unknown): string[] {
  if (Array.isArray(raw)) {
    return raw.map((x) => String(x).trim()).filter(Boolean);
  }
  if (typeof raw === 'string' && raw.trim()) {
    return raw
      .split('\n')
      .map((s) => s.trim())
      .filter(Boolean);
  }
  return [];
}

/** 与后端 resolve_catalog_basis 对齐的轻量前端摘取 */
export function catalogLinesFromOverview(ov: Record<string, unknown>, mode: string): string[] {
  if (mode === 'tech_dir') return asStringList(ov.tech_dir);
  if (mode === 'existing') {
    const existing = asStringList(ov.existing_toc);
    if (existing.length) return existing;
    return asStringList(ov.toc);
  }
  if (mode === 'part') {
    return asStringList(ov.part_basis_text).filter((ln) => !ln.startsWith('依据工程量清单'));
  }
  return [];
}

/** 规划页左栏所需的解析上下文；无解析结果（请求失败）返回 null。 */
export async function loadPlanParseContext(projectId: string): Promise<{
  overview: string;
  basisMode: string | null;
  catalogLines: string[];
  scoreItems: ScoreItem[];
  boqItems: BoqItem[];
  boqText: string;
} | null> {
  try {
    const parse = await getParseResult(projectId);
    const ov = parse.overview;
    let summary = '';
    let mode: string | null = null;
    let lines: string[] = [];
    if (ov && typeof ov === 'object' && !Array.isArray(ov)) {
      const rec = ov as Record<string, unknown>;
      const s = rec.summary;
      summary = typeof s === 'string' ? s : '';
      mode = typeof rec.basis_mode === 'string' ? rec.basis_mode : null;
      lines = catalogLinesFromOverview(rec, mode || 'score');
    }
    return {
      overview: summary,
      basisMode: mode,
      catalogLines: lines,
      scoreItems: coerceScoreItems(parse.scores),
      boqItems: Array.isArray(parse.boq_items) ? (parse.boq_items as BoqItem[]) : [],
      boqText: typeof parse.boq === 'string' ? parse.boq : '',
    };
  } catch {
    return null;
  }
}

/** Job 终态：优先 SSE，不可用时回退轮询。 */
export async function waitPlanJobDone(jobId: string) {
  const timeoutMs = 10 * 60 * 1000;
  try {
    const viaSse = await waitJobTerminalViaSse(jobId, { timeoutMs });
    if (viaSse.status === 'succeeded' || viaSse.status === 'failed') {
      return viaSse;
    }
  } catch {
    /* SSE 不可用时回退轮询 */
  }
  return pollJobUntilDone(jobId, { intervalMs: 800, timeoutMs });
}
