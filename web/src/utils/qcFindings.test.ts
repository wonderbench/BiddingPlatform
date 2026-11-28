import { describe, expect, it } from 'vitest';
import type { ChapterQcPublic } from '../api/generated/models';
import { canStartExport, formatQcSummary, groupQcByChapter, qcRuleLabel } from './qcFindings';

const finding = (severity: 'error' | 'warning' | 'info', rule_id = 'r') => ({
  rule_id,
  severity,
  message: 'm',
  fingerprint: `${rule_id}-${severity}`,
});

const chapter = (id: string, severities: Array<'error' | 'warning' | 'info'>): ChapterQcPublic => ({
  chapter_id: id,
  chapter_title: id,
  finding_count: severities.length,
  findings: severities.map((s) => finding(s)),
});

describe('groupQcByChapter', () => {
  it('drops clean chapters and sorts findings by severity', () => {
    const out = groupQcByChapter([chapter('a', []), chapter('b', ['info', 'error', 'warning'])]);
    expect(out.map((c) => c.chapter_id)).toEqual(['b']);
    expect(out[0].findings?.map((f) => f.severity)).toEqual(['error', 'warning', 'info']);
  });

  it('puts chapters with more errors first, stable otherwise', () => {
    const out = groupQcByChapter([
      chapter('w1', ['warning']),
      chapter('e1', ['error']),
      chapter('w2', ['warning']),
      chapter('e2', ['error', 'error']),
    ]);
    expect(out.map((c) => c.chapter_id)).toEqual(['e2', 'e1', 'w1', 'w2']);
  });
});

describe('formatQcSummary / qcRuleLabel', () => {
  it('formats non-zero counts only', () => {
    expect(formatQcSummary({ error: 2, warning: 0, info: 1 })).toBe('严重 2 · 提示 1');
    expect(formatQcSummary({ error: 0, warning: 0, info: 0 })).toBe('未发现问题');
  });

  it('falls back to rule id for unknown rules', () => {
    expect(qcRuleLabel('duplicate_paragraph')).toBe('段落重复');
    expect(qcRuleLabel('future_rule')).toBe('future_rule');
  });
});

describe('canStartExport', () => {
  const base = {
    canExport: false,
    baseReady: true,
    imageIssueCount: 0,
    allowImagePlaceholder: false,
    qcErrorCount: 0,
    acknowledgeQcErrors: false,
  };

  it('allows when preflight passes', () => {
    expect(canStartExport({ ...base, canExport: true })).toBe(true);
  });

  it('requires qc acknowledgement when only qc blocks', () => {
    const qc = { ...base, qcErrorCount: 3 };
    expect(canStartExport(qc)).toBe(false);
    expect(canStartExport({ ...qc, acknowledgeQcErrors: true })).toBe(true);
  });

  it('requires both acknowledgements when image and qc both block', () => {
    const both = { ...base, imageIssueCount: 1, qcErrorCount: 1 };
    expect(canStartExport({ ...both, allowImagePlaceholder: true })).toBe(false);
    expect(canStartExport({ ...both, acknowledgeQcErrors: true })).toBe(false);
    expect(
      canStartExport({ ...both, allowImagePlaceholder: true, acknowledgeQcErrors: true }),
    ).toBe(true);
  });

  it('never overrides non-overridable blocks', () => {
    expect(canStartExport({ ...base, acknowledgeQcErrors: true })).toBe(false);
    expect(canStartExport({ ...base, qcErrorCount: 1, acknowledgeQcErrors: true, baseReady: false })).toBe(false);
  });
});
