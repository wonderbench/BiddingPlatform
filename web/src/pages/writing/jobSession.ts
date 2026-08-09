import type { JobPublic } from '../../api/client';

/** 写标长任务会话键种类（sessionStorage）。 */
export type JobSessionKind = 'plan' | 'outline' | 'write';

const PLAN_TYPES = new Set(['gen_plan']);
const OUTLINE_TYPES = new Set([
  'gen_outline',
  'gen_outline_directions',
  'gen_outline_direction_one',
  'gen_outline_chapter_preview',
  'gen_outline_pipeline',
  'alloc_word_length',
]);
const WRITE_TYPES = new Set(['write_chapters', 'rewrite_chapter']);

export function storageKey(kind: JobSessionKind, projectId: string): string {
  return `bp.${kind}.job.${projectId}`;
}

export function rememberJob(kind: JobSessionKind, projectId: string, jobId: string): void {
  try {
    sessionStorage.setItem(storageKey(kind, projectId), jobId);
  } catch {
    /* 隐私模式等忽略 */
  }
}

export function clearJob(kind: JobSessionKind, projectId: string): void {
  try {
    sessionStorage.removeItem(storageKey(kind, projectId));
  } catch {
    /* ignore */
  }
}

export function readJob(kind: JobSessionKind, projectId: string): string | null {
  try {
    return sessionStorage.getItem(storageKey(kind, projectId));
  } catch {
    return null;
  }
}

function typesFor(kind: JobSessionKind): Set<string> {
  if (kind === 'plan') return PLAN_TYPES;
  if (kind === 'outline') return OUTLINE_TYPES;
  return WRITE_TYPES;
}

/**
 * 从活跃 Job 列表中挑选本步可恢复任务：优先 session 中的 id，否则按类型匹配最新一条。
 */
export function pickActiveJob(
  kind: JobSessionKind,
  items: JobPublic[],
  storedId: string | null,
): JobPublic | null {
  const types = typesFor(kind);
  const scoped = items.filter((j) => types.has(j.type));
  if (storedId) {
    const hit = scoped.find((j) => j.id === storedId) ?? items.find((j) => j.id === storedId);
    if (hit && types.has(hit.type)) return hit;
  }
  return scoped[0] ?? null;
}

/** 目录步：按 Job 类型（及流水线阶段）映射 UI 相位。 */
export function outlinePhaseForJobType(
  type: string,
  result?: Record<string, unknown> | null,
): 'directions' | 'tree' | 'alloc' | null {
  if (type === 'gen_outline_pipeline') {
    const stage = result?.pipeline_stage;
    if (stage === 'alloc') return 'alloc';
    if (stage === 'tree') return 'tree';
    return 'directions';
  }
  if (
    type === 'gen_outline_directions' ||
    type === 'gen_outline_direction_one' ||
    type === 'gen_outline_chapter_preview'
  ) {
    return 'directions';
  }
  if (type === 'gen_outline') return 'tree';
  if (type === 'alloc_word_length') return 'alloc';
  return null;
}

/** 从 Job.result 提取部分失败错误文案。 */
export function jobResultErrors(job: JobPublic): string[] {
  const raw = (job.result as { errors?: unknown } | null | undefined)?.errors;
  if (!Array.isArray(raw)) return [];
  return raw.filter((e): e is string => typeof e === 'string' && e.trim().length > 0);
}

export function jobOutcome(job: JobPublic): string | null {
  const o = (job.result as { outcome?: unknown } | null | undefined)?.outcome;
  return typeof o === 'string' ? o : null;
}

/** 正文 Job 字数超限告警文案；无超限返回 null。 */
export function jobLengthOvershootWarning(job: JobPublic): string | null {
  const result = job.result as
    | {
        length_overshoot_ratio?: unknown;
        length_exceed_count?: unknown;
        length_target_total?: unknown;
        length_actual_total?: unknown;
        length_leaf_count?: unknown;
        quality_flag_counts?: Record<string, unknown>;
      }
    | null
    | undefined;
  if (!result) return null;
  const ratio = Number(result.length_overshoot_ratio);
  const exceed = Number(result.length_exceed_count);
  const target = Number(result.length_target_total);
  const actual = Number(result.length_actual_total);
  const leaves = Number(result.length_leaf_count);
  if (!Number.isFinite(ratio) || ratio <= 0.05) return null;
  if (!Number.isFinite(exceed) || exceed <= 0) return null;
  const pct = Math.round(ratio * 1000) / 10;
  const leafPart =
    Number.isFinite(leaves) && leaves > 0 ? `${exceed}/${leaves} 节超各自目标` : `${exceed} 节超目标`;
  const sizePart =
    Number.isFinite(target) && target > 0 && Number.isFinite(actual)
      ? `，合计约 ${actual.toLocaleString()} / ${target.toLocaleString()} 字（+${pct}%）`
      : `（整体 +${pct}%）`;
  return `正文偏长：${leafPart}${sizePart}。可人工精简或按节重写。`;
}

/** 生成后软检查摘要（不阻断）；无命中返回 null。 */
export function jobQualityFlagsWarning(job: JobPublic): string | null {
  const counts = (job.result as { quality_flag_counts?: Record<string, unknown> } | null | undefined)
    ?.quality_flag_counts;
  if (!counts || typeof counts !== 'object') return null;
  const parts: string[] = [];
  const heading = Number(counts.leading_heading_eq_title);
  const over = Number(counts.overshoot_gt_120);
  const gan = Number(counts.placeholder_若干);
  const gui = Number(counts.placeholder_相关规定);
  if (Number.isFinite(heading) && heading > 0) parts.push(`${heading} 节文首标题与目录重复`);
  if (Number.isFinite(over) && over > 0) parts.push(`${over} 节超过目标 120%`);
  if (Number.isFinite(gan) && gan > 0) parts.push(`${gan} 节含「若干」`);
  if (Number.isFinite(gui) && gui > 0) parts.push(`${gui} 节含「相关规定」`);
  if (!parts.length) return null;
  return `质量提示：${parts.join('；')}。建议导出前人工复核。`;
}
