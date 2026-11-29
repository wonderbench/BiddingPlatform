/** API：chapters 域（由 client.ts 桶文件统一再导出）。 */

import type {
  ChapterEditingBy as ChapterEditingByGenerated,
  ChapterEditLeasePublic as ChapterEditLeasePublicGenerated,
  ChapterStatus,
  ChapterListPublic as ChapterListPublicGenerated,
  ChapterQcPublic as ChapterQcPublicGenerated,
  ChapterPublic as ChapterPublicGenerated,
  ProposalImportPublic as ProposalImportPublicGenerated,
  ProposalMappingItem as ProposalMappingItemGenerated,
  ProposalPendingAttachRequest as ProposalPendingAttachRequestGenerated,
  ProposalPendingListPublic as ProposalPendingListPublicGenerated,
  ProposalPreviewPublic as ProposalPreviewPublicGenerated,
  ProjectQcPublic as ProjectQcPublicGenerated,
  TerminologyCheckPublic as TerminologyCheckPublicGenerated,
  TerminologyFindingPublic as TerminologyFindingPublicGenerated,
} from './generated/models';
import { apiRequest } from './request';

export type TerminologyCheckPublic = TerminologyCheckPublicGenerated;

export type TerminologyFindingPublic = TerminologyFindingPublicGenerated;

export type ChapterQcPublic = ChapterQcPublicGenerated;

export type ProjectQcPublic = ProjectQcPublicGenerated;

export type ChapterPublic = ChapterPublicGenerated;

export type ChapterListPublic = ChapterListPublicGenerated;

export type ProjectFactCandidate = {
  id: string;
  candidate_value: string;
  source_kind: string;
  source_label: string;
  source_file_id: string | null;
  source_file_name: string | null;
  source_anchor: string | null;
  created_at?: string | null;
};

export type ProjectFactPublic = {
  id: string;
  project_id: string;
  fact_key: string;
  fact_value: string;
  source_anchor: string | null;
  status: string;
  scope: string;
  revision: number;
  source_file_id: string | null;
  updated_at?: string | null;
  candidates?: ProjectFactCandidate[];
};

export function listProjectFacts(projectId: string): Promise<{ items: ProjectFactPublic[] }> {
  return apiRequest<{ items: ProjectFactPublic[] }>(`/projects/${projectId}/facts`);
}

export function patchProjectFact(
  projectId: string,
  factId: string,
  payload: { fact_value?: string; status?: string; source_anchor?: string },
): Promise<ProjectFactPublic> {
  return apiRequest<ProjectFactPublic>(`/projects/${projectId}/facts/${factId}`, {
    method: 'PATCH',
    body: payload,
  });
}

/** 裁决事实冲突：candidate_id / keep_current / custom_value 三选一。 */
export function resolveProjectFact(
  projectId: string,
  factId: string,
  payload: { candidate_id: string } | { keep_current: true } | { custom_value: string },
): Promise<ProjectFactPublic> {
  return apiRequest<ProjectFactPublic>(`/projects/${projectId}/facts/${factId}/resolve`, {
    method: 'POST',
    body: payload,
  });
}

export type ChapterStaleRewriteResult = {
  job_ids: string[];
  chapter_ids: string[];
  skipped: string[];
};

/** 为所有因项目事实变更而过期（content_stale）的章节各入队一次重写。 */
export function rewriteStaleChapters(projectId: string): Promise<ChapterStaleRewriteResult> {
  return apiRequest<ChapterStaleRewriteResult>(`/projects/${projectId}/chapters/rewrite-stale`, {
    method: 'POST',
  });
}

export type ProposalImportResult = ProposalImportPublicGenerated;

export type ProposalMappingItem = ProposalMappingItemGenerated;

export type ProposalPreview = ProposalPreviewPublicGenerated;

export type ProposalPendingList = ProposalPendingListPublicGenerated;

export type ProposalPendingAttachPayload = ProposalPendingAttachRequestGenerated;

export function previewProposalMapping(
  projectId: string,
  contentMd: string,
): Promise<ProposalPreview> {
  return apiRequest<ProposalPreview>(`/projects/${projectId}/chapters/import-proposal/preview`, {
    method: 'POST',
    body: { content_md: contentMd },
  });
}

export function importProposalMarkdown(
  projectId: string,
  contentMd: string,
  items: ProposalMappingItem[],
): Promise<ProposalImportResult> {
  return apiRequest<ProposalImportResult>(`/projects/${projectId}/chapters/import-proposal`, {
    method: 'POST',
    body: { content_md: contentMd, items },
  });
}

export function listProposalPending(projectId: string): Promise<ProposalPendingList> {
  return apiRequest<ProposalPendingList>(`/projects/${projectId}/proposal-pending`);
}

export function attachProposalPending(
  projectId: string,
  pendingId: string,
  payload: ProposalPendingAttachPayload,
): Promise<ProposalImportResult> {
  return apiRequest<ProposalImportResult>(
    `/projects/${projectId}/proposal-pending/${pendingId}/attach`,
    { method: 'POST', body: payload },
  );
}

export function discardProposalPending(projectId: string, pendingId: string): Promise<null> {
  return apiRequest<null>(`/projects/${projectId}/proposal-pending/${pendingId}`, {
    method: 'DELETE',
  });
}

export function runChapterQc(
  projectId: string,
  chapterId: string,
): Promise<ChapterQcPublic> {
  return apiRequest<ChapterQcPublic>(`/projects/${projectId}/chapters/${chapterId}/qc`, {
    method: 'POST',
  });
}

export function runProjectQc(projectId: string): Promise<ProjectQcPublic> {
  return apiRequest<ProjectQcPublic>(`/projects/${projectId}/chapters/qc`, { method: 'POST' });
}

export function listChapters(
  projectId: string,
  opts?: { summary?: boolean },
): Promise<ChapterListPublic> {
  const q = opts?.summary ? '?summary=true' : '';
  return apiRequest<ChapterListPublic>(`/projects/${projectId}/chapters${q}`);
}

export function patchChapter(
  projectId: string,
  chapterId: string,
  payload: { content_md?: string; status?: ChapterStatus; expected_version: number },
): Promise<ChapterPublic> {
  return apiRequest<ChapterPublic>(`/projects/${projectId}/chapters/${chapterId}`, {
    method: 'PATCH',
    body: payload,
  });
}

export type ChapterEditLeasePublic = ChapterEditLeasePublicGenerated;

export type ChapterEditingBy = ChapterEditingByGenerated;

/** 获取/续约章节软编辑租约；他人持有时返回 held_by_other，不阻断编辑。 */
export function acquireChapterEditLease(
  projectId: string,
  chapterId: string,
): Promise<ChapterEditLeasePublic> {
  return apiRequest<ChapterEditLeasePublic>(`/projects/${projectId}/chapters/${chapterId}/edit-lease`, {
    method: 'POST',
    body: {},
  });
}

export function releaseChapterEditLease(
  projectId: string,
  chapterId: string,
  options: { keepalive?: boolean } = {},
): Promise<ChapterEditLeasePublic> {
  return apiRequest<ChapterEditLeasePublic>(`/projects/${projectId}/chapters/${chapterId}/edit-lease`, {
    method: 'DELETE',
    keepalive: options.keepalive,
  });
}

export function getChapter(projectId: string, chapterId: string): Promise<ChapterPublic> {
  return apiRequest<ChapterPublic>(`/projects/${projectId}/chapters/${chapterId}`);
}

export function checkChapterTerminology(
  projectId: string,
  payload?: { chapter_id?: string },
): Promise<TerminologyCheckPublic> {
  return apiRequest<TerminologyCheckPublic>(`/projects/${projectId}/chapters/terminology-check`, {
    method: 'POST',
    body: payload ?? {},
  });
}

export function writeChapters(
  projectId: string,
  payload?: { node_ids?: string[]; force?: boolean; model_ref?: string },
): Promise<{ job_id: string }> {
  return apiRequest<{ job_id: string }>(`/projects/${projectId}/chapters/write`, {
    method: 'POST',
    body: payload ?? {},
  });
}

export function rewriteChapter(
  projectId: string,
  chapterId: string,
  payload?: { model_ref?: string; requirements?: string },
): Promise<{ job_id: string }> {
  return apiRequest<{ job_id: string }>(`/projects/${projectId}/chapters/${chapterId}/rewrite`, {
    method: 'POST',
    body: payload ?? {},
  });
}

export function confirmWrite(projectId: string): Promise<ChapterListPublic> {
  return apiRequest<ChapterListPublic>(`/projects/${projectId}/write/confirm`, {
    method: 'POST',
    body: {},
  });
}

export type WriteAssistField = 'direction' | 'require';

export function writeAssist(
  projectId: string,
  payload: { outline_node_id: string; field: WriteAssistField; hint?: string },
): Promise<{ text: string }> {
  return apiRequest<{ text: string }>(`/projects/${projectId}/chapters/write-assist`, {
    method: 'POST',
    body: payload,
  });
}

export type TextTransformAction = 'expand' | 'shrink' | 'rewrite' | 'summarize_table';

export function fetchTextTransform(
  projectId: string,
  payload: {
    outline_node_id: string;
    action: TextTransformAction;
    selected_text: string;
    hint?: string;
  },
): Promise<{ text: string }> {
  return apiRequest<{ text: string }>(`/projects/${projectId}/chapters/text-transform`, {
    method: 'POST',
    body: payload,
  });
}

export function fetchImageKeywords(
  projectId: string,
  payload: { outline_node_id: string; content_excerpt?: string },
): Promise<{ keywords: string[] }> {
  return apiRequest<{ keywords: string[] }>(`/projects/${projectId}/chapters/image-keywords`, {
    method: 'POST',
    body: payload,
  });
}
