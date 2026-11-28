export const UNPRICED_LABEL = '未定价';

/** 成本展示：null 表示模型未配置单价，绝不显示为 0。 */
export function formatCny(value: number | null | undefined): string {
  if (value === null || value === undefined) return UNPRICED_LABEL;
  if (value > 0 && value < 0.01) return '< ¥0.01';
  return `¥${value.toFixed(2)}`;
}

export function formatTokens(n: number): string {
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(2)}M`;
  if (n >= 1_000) return `${(n / 1_000).toFixed(1)}K`;
  return String(n);
}

/** 排序比较：未定价（null）恒排在已定价之后。 */
export function compareCost(a: number | null, b: number | null): number {
  if (a === null && b === null) return 0;
  if (a === null) return 1;
  if (b === null) return -1;
  return a - b;
}

const OPERATION_LABELS: Record<string, string> = {
  mineru_parse: '文件解析',
  extract_overview_summary: '概览提取',
  extract_overview_facts: '事实提取',
  extract_scores: '评分提取',
  extract_tech_dir: '技术目录提取',
  format_existing_toc: '目录整理',
  gen_plan: '方案生成',
  gen_outline: '目录生成',
  gen_outline_directions: '目录方向',
  gen_outline_directions_batch: '目录方向',
  gen_outline_direction_one: '目录方向',
  gen_outline_chapter_preview: '目录预览',
  alloc_word_length: '字数分配',
  rewrite_chapter: '章节重写',
  repair_chapter: '章节修复',
  image_keywords: '配图关键词',
  enrich_knowledge: '知识增强',
  audit_extract_framework: '审核框架',
  audit_content_qc: '审核质检',
  json_syntax_repair: 'JSON 修复',
};

export function operationLabel(op: string | null): string {
  if (!op) return '—';
  if (OPERATION_LABELS[op]) return OPERATION_LABELS[op];
  if (op.startsWith('outline_ai')) return '目录 AI 编辑';
  if (op.includes('write_chapter') || op.startsWith('write')) return '章节撰写';
  return op;
}

export const COST_STATUS_LABEL: Record<string, string> = {
  priced: '已定价',
  partial: '部分未定价',
  unpriced: UNPRICED_LABEL,
};
