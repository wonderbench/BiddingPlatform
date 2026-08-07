/** Q-02：按评分点对章节正文做关键词覆盖扫描（启发式，非向量/LLM）。 */

import type { ScoreItem } from './scoreItems';

export type ScoreResponseLevel = 'covered' | 'weak' | 'missing' | 'empty';

export type ScoreResponseHit = {
  item: ScoreItem;
  level: ScoreResponseLevel;
  /** 命中的提示语 */
  hits: string[];
  /** 参与扫描的提示语 */
  cues: string[];
};

const STOP = new Set([
  '的',
  '和',
  '与',
  '及',
  '等',
  '或',
  '对',
  '在',
  '为',
  '了',
  '是',
  '有',
  '其',
  '本',
  '该',
  '将',
  '应',
  '须',
  '需',
  '可',
  '并',
  '按',
  '以',
  '从',
  '到',
  '中',
  '上',
  '下',
  '方案',
  '措施',
  '要求',
  '内容',
  '情况',
  '得分',
  '不得分',
  '满分',
  '评分',
  '细则',
  '标准',
  '投标人',
  '招标人',
  '项目',
]);

const SPLIT_RE = /[\s,，。；;：:、（）()【】\[\]《》<>／/\-—_|]+/;

/** 从评分项名称/细则抽出用于正文检索的提示语。 */
export function extractCoverageCues(item: ScoreItem): string[] {
  const cues: string[] = [];
  const name = (item.name || '').trim();
  if (name.length >= 2) cues.push(name);

  const blob = `${item.name || ''}\n${item.detail || ''}`;
  for (const part of blob.split(SPLIT_RE)) {
    const t = part.trim();
    if (t.length < 2) continue;
    if (/^\d+(\.\d+)?$/.test(t)) continue;
    if (STOP.has(t)) continue;
    // 过长短语噪音大，截到 16 字
    const cue = t.length > 16 ? t.slice(0, 16) : t;
    if (!cues.includes(cue)) cues.push(cue);
  }

  return cues.slice(0, 12);
}

function normalizeBody(content: string): string {
  return content.replace(/\s+/g, '');
}

export function scanScoreItemResponse(
  content: string,
  item: ScoreItem,
): ScoreResponseHit {
  const cues = extractCoverageCues(item);
  const body = (content || '').trim();
  if (!body) {
    return { item, level: 'empty', hits: [], cues };
  }

  const hay = normalizeBody(body);
  const name = (item.name || '').trim();
  const hits: string[] = [];

  if (name.length >= 2 && hay.includes(normalizeBody(name))) {
    hits.push(name);
  }
  for (const cue of cues) {
    if (cue === name) continue;
    if (hay.includes(normalizeBody(cue)) && !hits.includes(cue)) {
      hits.push(cue);
    }
  }

  if (hits.length === 0) {
    return { item, level: 'missing', hits, cues };
  }

  // 名称命中，或多数提示语命中 → 已覆盖；否则弱覆盖
  const nameHit = name.length >= 2 && hits.includes(name);
  const ratio = cues.length ? hits.length / cues.length : 0;
  if (nameHit || ratio >= 0.5) {
    return { item, level: 'covered', hits, cues };
  }
  return { item, level: 'weak', hits, cues };
}

export function scanChapterScoreResponses(
  content: string,
  items: ScoreItem[],
): ScoreResponseHit[] {
  return items.map((item) => scanScoreItemResponse(content, item));
}

export type ChapterResponseSummary = {
  covered: number;
  weak: number;
  missing: number;
  empty: number;
  /** 章节列表角标：有缺漏或弱覆盖时提示 */
  badge: 'ok' | 'weak' | 'missing' | 'empty' | null;
};

export function summarizeChapterResponses(hits: ScoreResponseHit[]): ChapterResponseSummary {
  const summary: ChapterResponseSummary = {
    covered: 0,
    weak: 0,
    missing: 0,
    empty: 0,
    badge: null,
  };
  if (!hits.length) return summary;
  for (const h of hits) {
    summary[h.level] += 1;
  }
  if (summary.missing > 0) summary.badge = 'missing';
  else if (summary.weak > 0) summary.badge = 'weak';
  else if (summary.empty === hits.length) summary.badge = 'empty';
  else summary.badge = 'ok';
  return summary;
}

export function responseLevelLabel(level: ScoreResponseLevel): string {
  switch (level) {
    case 'covered':
      return '已覆盖';
    case 'weak':
      return '弱覆盖';
    case 'missing':
      return '未覆盖';
    case 'empty':
      return '无正文';
    default:
      return level;
  }
}
