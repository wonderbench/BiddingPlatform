import type { LotOption } from '../../../api/client';
import type { ScoreItem } from '../../../utils/scoreItems';
import type { BasisMode } from './entryOptions';
import type { OverviewFacts } from './overviewFacts';

export interface OverviewPayloadInput {
  title: string;
  overview: string;
  tocText: string;
  techDirText: string;
  existingTocText: string;
  partBasisText: string;
  basis: BasisMode;
  basisEditorValue: string;
  lots: LotOption[];
  lotRules: string;
  selectedLotId: string | null;
  overviewFacts: OverviewFacts | null;
  overviewExtras: {
    missing_fields?: string[];
    summary_source?: string;
    procurement_scope?: unknown;
  };
}

/** 评分项落盘形态：丢弃空行，名称缺省时取细则首行 */
export function buildScoresPayload(items: ScoreItem[]) {
  return items
    .filter((s) => s.name.trim() || (s.detail || '').trim())
    .map((s) => ({
      id: s.id,
      name: s.name.trim() || (s.detail || '').trim().split('\n')[0] || '未命名评分项',
      points: s.points ?? null,
      detail: (s.detail || '').trim(),
      source: s.source || 'manual',
      ...(s.category ? { category: s.category } : {}),
      ...(s.section ? { section: s.section } : {}),
      ...(s.confidence != null ? { confidence: s.confidence } : {}),
    }));
}

/** 概况落盘形态：toc 来源随当前「技术标目录依据」页签变化 */
export function buildOverviewPayload(input: OverviewPayloadInput) {
  const {
    title,
    overview,
    tocText,
    techDirText,
    existingTocText,
    partBasisText,
    basis,
    basisEditorValue,
    lots,
    lotRules,
    selectedLotId,
    overviewFacts,
    overviewExtras,
  } = input;
  const docToc = tocText
    .split('\n')
    .map((s) => s.trim())
    .filter(Boolean);
  const techDir = techDirText
    .split('\n')
    .map((s) => s.trim())
    .filter(Boolean);
  const existingToc = existingTocText
    .split('\n')
    .map((s) => s.trimEnd())
    .filter((s) => s.trim());
  // 按当前目录依据页签决定写入 overview.toc 的来源（供后续规划消费）
  let basisToc = docToc;
  let basisMode: 'score' | 'tech_dir' | 'existing' | 'part' = 'score';
  if (basis === '按技术标目录要求') {
    basisMode = 'tech_dir';
    basisToc = techDir.length ? techDir : docToc;
  } else if (basis === '按已有目录生成') {
    basisMode = 'existing';
    basisToc = existingToc.length
      ? existingToc.map((s) => s.trim()).filter(Boolean)
      : docToc;
  } else if (basis === '按分部分项') {
    basisMode = 'part';
    const partLines = (partBasisText.trim() ? partBasisText : basisEditorValue)
      .split('\n')
      .map((s) => s.trim())
      .filter(Boolean)
      .filter((s) => !s.startsWith('依据工程量清单'));
    basisToc = partLines.length ? partLines : docToc;
  } else {
    basisMode = 'score';
    // 评分项模式仍保留招文 toc，规划侧另读 scores
    basisToc = docToc;
  }
  return {
    title: title.trim() || '未命名方案',
    summary: overview.trim(),
    toc: basisToc,
    sections: basisToc,
    doc_toc: docToc,
    tech_dir: techDir,
    existing_toc: existingToc,
    existing_toc_text: existingTocText,
    part_basis_text: partBasisText,
    basis_mode: basisMode,
    lots,
    lot_rules: lotRules || null,
    selected_lot_id: selectedLotId,
    ...(overviewFacts ? { facts: overviewFacts } : {}),
    ...(overviewExtras.missing_fields ? { missing_fields: overviewExtras.missing_fields } : {}),
    ...(overviewExtras.summary_source
      ? { summary_source: overviewExtras.summary_source }
      : {}),
    ...(overviewExtras.procurement_scope
      ? { procurement_scope: overviewExtras.procurement_scope }
      : {}),
  };
}
