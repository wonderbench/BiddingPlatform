/** API：parse 域（由 client.ts 桶文件统一再导出）。 */

import type {
  ParseResultPublic as ParseResultPublicGenerated,
  ParseMarkdownPublic as ParseMarkdownPublicGenerated,
  WritingManifestPublic as WritingManifestPublicGenerated,
  SourceFilePublic as SourceFilePublicGenerated,
} from './generated/models';
import { apiMultipart, apiRequest } from './request';

export type WritingManifestPublic = WritingManifestPublicGenerated;

export type ParseMarkdownPublic = ParseMarkdownPublicGenerated;

export type SourceFilePublic = SourceFilePublicGenerated;

export type ParseStartResult = {
  job_id: string;
  job_type: string;
  parse_status: string;
};

export type ParseResultPublic = ParseResultPublicGenerated;

/** 结构化清单行（与 parse.boq_items 对齐；gen:api 后也可走生成类型） */
export type BoqItem = {
  group?: string | null;
  seq?: string | null;
  name?: string | null;
  feature?: string | null;
  unit?: string | null;
  qty?: string | null;
  price?: string | null;
  /** 所属附件锚点，如「附件1」，供多标段过滤 */
  attachment?: string | null;
};

/** 解析识别的标段/分包 */
export type LotOption = {
  id: string;
  name: string;
  brief?: string | null;
  budget?: string | null;
  attachment?: string | null;
  end_date?: string | null;
};

export function listProjectSources(projectId: string): Promise<SourceFilePublic[]> {
  return apiRequest<SourceFilePublic[]>(`/projects/${projectId}/sources`);
}

export function uploadProjectSource(
  projectId: string,
  kind: 'original' | 'md' | 'attach' | 'addendum',
  file: File,
): Promise<SourceFilePublic> {
  const form = new FormData();
  form.append('kind', kind);
  form.append('file', file);
  return apiMultipart<SourceFilePublic>(`/projects/${projectId}/sources`, form);
}

export function startProjectParse(
  projectId: string,
  payload: {
    mode: 'mineru' | 'markdown';
    source_file_id?: string;
    quality_tier?: 'light' | 'quality';
    model_tier?: 'standard' | 'flagship' | 'expert';
  },
): Promise<ParseStartResult> {
  return apiRequest<ParseStartResult>(`/projects/${projectId}/parse`, {
    method: 'POST',
    body: payload,
  });
}

/** 复用已落盘 MD 重抽目录/清单；quality 可额外整理概况 */
export function reExtractParseStructure(
  projectId: string,
  payload?: {
    quality_tier?: 'light' | 'quality';
    model_tier?: 'standard' | 'flagship' | 'expert';
    refresh_scores?: boolean;
  },
): Promise<ParseStartResult> {
  return apiRequest<ParseStartResult>(`/projects/${projectId}/parse-result/re-extract`, {
    method: 'POST',
    body: payload ?? {},
  });
}

export function formatExistingToc(
  projectId: string,
  payload: {
    text: string;
    model_tier?: 'standard' | 'flagship' | 'expert';
  },
): Promise<{
  toc: string[];
  markdown: string;
  source: string;
  model_id?: string | null;
  note?: string | null;
}> {
  return apiRequest(`/projects/${projectId}/parse-result/format-existing-toc`, {
    method: 'POST',
    body: payload,
  });
}

export function getParseResult(projectId: string): Promise<ParseResultPublic> {
  return apiRequest<ParseResultPublic>(`/projects/${projectId}/parse-result`);
}

export function getParseMarkdown(
  projectId: string,
  params?: { cursor?: number; max_chars?: number },
): Promise<ParseMarkdownPublic> {
  const query = new URLSearchParams();
  if (params?.cursor != null) query.set('cursor', String(params.cursor));
  if (params?.max_chars != null) query.set('max_chars', String(params.max_chars));
  const suffix = query.size ? `?${query.toString()}` : '';
  return apiRequest<ParseMarkdownPublic>(`/projects/${projectId}/parse-result/markdown${suffix}`);
}

export function getWritingManifest(projectId: string): Promise<WritingManifestPublic> {
  return apiRequest<WritingManifestPublic>(`/projects/${projectId}/writing-manifest`);
}

export function patchParseResult(
  projectId: string,
  payload: {
    overview?: Record<string, unknown> | string;
    scores?: unknown;
    veto?: unknown;
    quality?: Record<string, unknown>;
    boq?: string | null;
    boq_items?: BoqItem[] | null;
    markdown_text?: string;
    expected_revision: number;
    relock_lot?: boolean;
  },
): Promise<ParseResultPublic> {
  return apiRequest<ParseResultPublic>(`/projects/${projectId}/parse-result`, {
    method: 'PATCH',
    body: payload,
  });
}

export function confirmParseResult(
  projectId: string,
  payload?: { acknowledge_empty_scores?: boolean; acknowledge_low_confidence?: boolean },
): Promise<ParseResultPublic> {
  return apiRequest<ParseResultPublic>(`/projects/${projectId}/parse-result/confirm`, {
    method: 'POST',
    body: payload ?? {},
  });
}
