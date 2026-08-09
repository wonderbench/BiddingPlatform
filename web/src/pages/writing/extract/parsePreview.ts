/** 解析 Job 中间 parse_preview 合并辅助。 */

export type ParseModuleStatus =
  | 'pending'
  | 'running'
  | 'done'
  | 'empty'
  | 'absent'
  | 'failed';

export type ParseModuleState = {
  status: ParseModuleStatus;
  label?: string;
  count?: number;
  note?: string;
};

export type ParsePreview = {
  kind: 'parse_preview';
  stage: string;
  modules: Record<string, ParseModuleState>;
  progress?: { done: number; total: number };
  overview_summary?: string;
  overview_facts?: Record<string, unknown>;
  scores?: unknown[];
  veto?: unknown[];
  tech_dir?: string[];
  boq?: string;
  boq_items?: unknown[];
  veto_count?: number;
};

const MODULE_ORDER = ['overview', 'scores', 'tech_dir', 'boq', 'dark'] as const;

export function readParsePreview(result: unknown): ParsePreview | null {
  if (!result || typeof result !== 'object') return null;
  const row = result as Record<string, unknown>;
  if (row.kind === 'parse_preview' && row.modules && typeof row.modules === 'object') {
    return row as unknown as ParsePreview;
  }
  // 兼容 progress 包一层
  if (row.parse_preview && typeof row.parse_preview === 'object') {
    return readParsePreview(row.parse_preview);
  }
  return null;
}

export function orderedParseModules(
  preview: ParsePreview | null,
): { key: string; state: ParseModuleState }[] {
  if (!preview?.modules) return [];
  const seen = new Set<string>();
  const out: { key: string; state: ParseModuleState }[] = [];
  for (const key of MODULE_ORDER) {
    const state = preview.modules[key];
    if (state) {
      out.push({ key, state });
      seen.add(key);
    }
  }
  for (const [key, state] of Object.entries(preview.modules)) {
    if (!seen.has(key)) out.push({ key, state });
  }
  return out;
}

export function parseProgressLabel(preview: ParsePreview | null, recognizing: boolean): string {
  if (!recognizing) return '';
  if (!preview?.progress) return '解析中…';
  const { done, total } = preview.progress;
  const running = orderedParseModules(preview).find((m) => m.state.status === 'running');
  const tip = running?.state.label ? ` · ${running.state.label}提取中` : '';
  return `解析中 · 已完成 ${done}/${total}${tip}`;
}

export const PARSE_JOB_TYPES = new Set([
  'parse_mineru',
  'parse_markdown',
  'extract_structure',
]);
