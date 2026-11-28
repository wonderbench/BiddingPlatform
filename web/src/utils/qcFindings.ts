import type { ChapterQcPublic, ChapterQcFindingPublic } from '../api/generated/models';

export type QcSeverity = ChapterQcFindingPublic['severity'];

export const QC_SEVERITY_LABEL: Record<QcSeverity, string> = {
  error: '严重',
  warning: '警告',
  info: '提示',
};

export const QC_SEVERITY_COLOR: Record<QcSeverity, string> = {
  error: 'error',
  warning: 'warning',
  info: 'default',
};

export const QC_RULE_LABEL: Record<string, string> = {
  empty_content: '正文为空',
  fact_missing: '事实缺失',
  fact_duration_conflict: '工期不一致',
  fact_name_variant: '项目名称不一致',
  veto_response_missing: '废标项未响应',
  veto_mention: '废标项提及',
  duplicate_paragraph: '段落重复',
  word_count_low: '字数不足',
  word_count_high: '字数超标',
};

const SEVERITY_ORDER: Record<QcSeverity, number> = { error: 0, warning: 1, info: 2 };

export function qcRuleLabel(ruleId: string): string {
  return QC_RULE_LABEL[ruleId] ?? ruleId;
}

/** 仅保留有问题的章节；章内按严重度排序，严重问题多的章节靠前（同级保持原目录顺序）。 */
export function groupQcByChapter(chapters: ChapterQcPublic[]): ChapterQcPublic[] {
  return chapters
    .filter((c) => (c.findings?.length ?? 0) > 0)
    .map((c) => ({
      ...c,
      findings: [...(c.findings ?? [])].sort(
        (a, b) => SEVERITY_ORDER[a.severity] - SEVERITY_ORDER[b.severity],
      ),
    }))
    .sort((a, b) => errorCount(b) - errorCount(a));
}

function errorCount(chapter: ChapterQcPublic): number {
  return (chapter.findings ?? []).filter((f) => f.severity === 'error').length;
}

export function formatQcSummary(total: { error: number; warning: number; info: number }): string {
  const parts: string[] = [];
  if (total.error) parts.push(`严重 ${total.error}`);
  if (total.warning) parts.push(`警告 ${total.warning}`);
  if (total.info) parts.push(`提示 ${total.info}`);
  return parts.length ? parts.join(' · ') : '未发现问题';
}

/**
 * 导出按钮是否可点：失效图片与质检严重问题各自需要显式确认，
 * 其余阻断（缺目录/正文）不可被覆盖。
 */
export function canStartExport(input: {
  canExport: boolean;
  baseReady: boolean;
  imageIssueCount: number;
  allowImagePlaceholder: boolean;
  qcErrorCount: number;
  acknowledgeQcErrors: boolean;
}): boolean {
  if (input.canExport) return true;
  if (!input.baseReady) return false;
  const imageOk = input.imageIssueCount === 0 || input.allowImagePlaceholder;
  const qcOk = input.qcErrorCount === 0 || input.acknowledgeQcErrors;
  // 至少有一类可确认的阻断才允许覆盖，否则说明是其它不可覆盖的原因
  const overridable = input.imageIssueCount > 0 || input.qcErrorCount > 0;
  return overridable && imageOk && qcOk;
}
