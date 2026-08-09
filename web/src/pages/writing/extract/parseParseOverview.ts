import type { LotOption } from '../../../api/client';
import {
  coerceBizKey,
  coerceSubtype,
  type EngineeringIndustryType,
  type SupervisionTestingSubtypeType,
} from './bizIndustry';

export type ParseOverviewBasisKey = 'tech_dir' | 'existing' | 'part' | 'score' | '';

export type ParsedParseOverview = {
  summary: string;
  resultTitle: string;
  tocTitles: string[];
  techDirTitles: string[];
  existingTitles: string[];
  apiBiz: EngineeringIndustryType | null;
  apiSubtype: SupervisionTestingSubtypeType | null;
  partBasisText: string | null;
  basisMode: ParseOverviewBasisKey;
  lots: LotOption[];
  selectedLotId: string | null;
  lotRules: string;
  /** overview.facts 原始对象（可空） */
  facts: Record<string, unknown> | null;
  /** overview 非对象时清空标段相关状态 */
  resetLots: boolean;
};

function stringTitles(raw: unknown): string[] {
  if (!Array.isArray(raw)) return [];
  return (raw as unknown[]).map((x) => String(x).trim()).filter(Boolean);
}

/** 从 parse result.overview 抽取纯字段（不含 React 状态写入） */
export function parseParseOverview(ov: unknown): ParsedParseOverview {
  const empty: ParsedParseOverview = {
    summary: '',
    resultTitle: '',
    tocTitles: [],
    techDirTitles: [],
    existingTitles: [],
    apiBiz: null,
    apiSubtype: null,
    partBasisText: null,
    basisMode: '',
    lots: [],
    selectedLotId: null,
    lotRules: '',
    facts: null,
    resetLots: true,
  };

  if (typeof ov === 'string') {
    return { ...empty, summary: ov, resetLots: false };
  }

  if (!ov || typeof ov !== 'object') {
    return empty;
  }

  const obj = ov as Record<string, unknown>;
  let summary = typeof obj.summary === 'string' ? obj.summary : '';
  const resultTitle = typeof obj.title === 'string' ? obj.title : '';
  const apiBiz =
    coerceBizKey(obj.detected_biz_type) || coerceBizKey(obj.biz_type);
  const apiSubtype =
    coerceSubtype(obj.detected_biz_subtype) || coerceSubtype(obj.biz_subtype);

  const tocRaw = Array.isArray(obj.toc)
    ? obj.toc
    : Array.isArray(obj.sections)
      ? obj.sections
      : [];
  const tocTitles = stringTitles(tocRaw);
  const techDirTitles = stringTitles(obj.tech_dir);
  let existingTitles = stringTitles(obj.existing_toc);
  if (typeof obj.existing_toc_text === 'string' && obj.existing_toc_text.trim()) {
    existingTitles = obj.existing_toc_text
      .split('\n')
      .map((s) => s.trimEnd())
      .filter((s) => s.trim());
  }

  const partBasisText =
    typeof obj.part_basis_text === 'string' && obj.part_basis_text.trim()
      ? obj.part_basis_text
      : null;

  let basisMode: ParseOverviewBasisKey = '';
  const basisModeRaw = typeof obj.basis_mode === 'string' ? obj.basis_mode : '';
  if (basisModeRaw === 'tech_dir') basisMode = 'tech_dir';
  else if (basisModeRaw === 'existing') basisMode = 'existing';
  else if (basisModeRaw === 'part') basisMode = 'part';
  else if (basisModeRaw === 'score') basisMode = 'score';

  const parsedLots: LotOption[] = [];
  const rawLots = Array.isArray(obj.lots) ? obj.lots : [];
  for (const x of rawLots) {
    if (!x || typeof x !== 'object') continue;
    const row = x as Record<string, unknown>;
    const id = typeof row.id === 'string' ? row.id : '';
    const lotName = typeof row.name === 'string' ? row.name : '';
    if (!id || !lotName) continue;
    parsedLots.push({
      id,
      name: lotName,
      brief: typeof row.brief === 'string' ? row.brief : null,
      budget: typeof row.budget === 'string' ? row.budget : null,
      attachment: typeof row.attachment === 'string' ? row.attachment : null,
      end_date: typeof row.end_date === 'string' ? row.end_date : null,
    });
  }

  const selectedLotId =
    typeof obj.selected_lot_id === 'string' && obj.selected_lot_id
      ? obj.selected_lot_id
      : null;
  const lotRules = typeof obj.lot_rules === 'string' ? obj.lot_rules : '';
  const facts =
    obj.facts && typeof obj.facts === 'object' && !Array.isArray(obj.facts)
      ? (obj.facts as Record<string, unknown>)
      : null;

  return {
    summary,
    resultTitle,
    tocTitles,
    techDirTitles,
    existingTitles,
    apiBiz,
    apiSubtype,
    partBasisText,
    basisMode,
    lots: parsedLots,
    selectedLotId,
    lotRules,
    facts,
    resetLots: false,
  };
}
