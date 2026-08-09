import type { ParseResultPublic } from '../../../api/client';

export type ParseCompleteness = 'ok' | 'partial';

export type ParsedQualitySnapshot = {
  completeness: ParseCompleteness | null;
  completenessReasons: string[];
  scoreCount: number | null;
  overviewRegionChars: number | null;
};

export function readParseQuality(result: ParseResultPublic): ParsedQualitySnapshot {
  const q = result.quality;
  if (!q || typeof q !== 'object') {
    return {
      completeness: null,
      completenessReasons: [],
      scoreCount: null,
      overviewRegionChars: null,
    };
  }
  const row = q as Record<string, unknown>;
  const rawCompleteness = row.completeness;
  const completeness =
    rawCompleteness === 'ok' || rawCompleteness === 'partial'
      ? (rawCompleteness as ParseCompleteness)
      : null;
  const reasonsRaw = row.completeness_reasons;
  const completenessReasons = Array.isArray(reasonsRaw)
    ? reasonsRaw.map((x) => String(x).trim()).filter(Boolean)
    : [];
  const scoreCount = typeof row.score_count === 'number' ? row.score_count : null;
  const overviewRegionChars =
    typeof row.overview_region_chars === 'number' ? row.overview_region_chars : null;
  return {
    completeness,
    completenessReasons,
    scoreCount,
    overviewRegionChars,
  };
}

/** 解析完成后的横幅：partial 优先于绿色「已完成」 */
export function isParsePartialBanner(input: {
  projectParseStatus: string | null;
  quality: ParsedQualitySnapshot;
  extracted: boolean;
  scoreItemCount: number;
  lastParseTier: 'light' | 'quality' | null;
}): boolean {
  const { projectParseStatus, quality, extracted, scoreItemCount, lastParseTier } = input;
  if (projectParseStatus === 'partial') return true;
  if (quality.completeness === 'partial') return true;
  if (
    extracted &&
    scoreItemCount === 0 &&
    (lastParseTier === 'quality' || quality.scoreCount === 0)
  ) {
    return true;
  }
  return false;
}

export function parsePartialReasonShort(input: {
  quality: ParsedQualitySnapshot;
  scoreItemCount: number;
}): string {
  const { quality, scoreItemCount } = input;
  const reasonLabel: Record<string, string> = {
    empty_scores: '缺评分项',
    overview_failed: '概况整理失败',
    overview_region_thin: '概况偏弱',
    overview_facts_failed: '概况事实未抽全',
    overview_summary_failed: '概况摘要未成',
    overview_ai_incomplete: '概况仅规则结果',
    empty_veto: '否决条款偏少',
    scores_preserved_on_fail: '评分沿用上次',
  };
  const fromApi = quality.completenessReasons
    .slice(0, 2)
    .map((x) => reasonLabel[x] || x)
    .join('；');
  if (fromApi) return fromApi;
  const bits: string[] = [];
  if (scoreItemCount === 0 || quality.scoreCount === 0) bits.push('缺评分项');
  if (
    quality.overviewRegionChars !== null &&
    quality.overviewRegionChars < 800 &&
    quality.overviewRegionChars > 0
  ) {
    bits.push('概况偏弱');
  } else if (!bits.length && quality.completeness === 'partial') {
    bits.push('概况偏弱');
  }
  return bits.join('；') || '部分字段未抽到，请补录或重抽';
}

export type ParseBannerView = {
  alertType: 'success' | 'warning' | 'info';
  message: string;
  description?: string;
};

export function buildParseBanner(input: {
  recognizing: boolean;
  jobStatus: string | null;
  projectParseStatus: string | null;
  quality: ParsedQualitySnapshot;
  extracted: boolean;
  scoreItemCount: number;
  lastParseTier: 'light' | 'quality' | null;
  parseError: string | null;
}): ParseBannerView | null {
  const {
    recognizing,
    jobStatus,
    projectParseStatus,
    quality,
    extracted,
    scoreItemCount,
    lastParseTier,
    parseError,
  } = input;
  if (!jobStatus || parseError) return null;

  if (recognizing) {
    return {
      alertType: 'info',
      message: `解析进行中（${jobStatus}）…`,
    };
  }

  const partial = isParsePartialBanner({
    projectParseStatus,
    quality,
    extracted,
    scoreItemCount,
    lastParseTier,
  });

  if (partial) {
    const reason = parsePartialReasonShort({ quality, scoreItemCount });
    return {
      alertType: 'warning',
      message: '解析部分完成',
      description: `${reason}。可继续补录或点「重抽」；进入规划前请核对评分项与概况。`,
    };
  }

  if (jobStatus === 'succeeded' || projectParseStatus === 'succeeded') {
    return { alertType: 'success', message: '解析已完成' };
  }
  if (jobStatus === 'manual' || projectParseStatus === 'manual') {
    return { alertType: 'success', message: '已保存手动补录' };
  }

  return {
    alertType: 'info',
    message: `状态：${jobStatus}`,
  };
}
