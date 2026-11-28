/** API：knowledge 域（由 client.ts 桶文件统一再导出）。 */

import type {
  KnowledgeEvidenceListPublic as KnowledgeEvidenceListPublicGenerated,
  KnowledgeEvidencePublic as KnowledgeEvidencePublicGenerated,
  KnowledgeItemPublic as KnowledgeItemPublicGenerated,
  KnowledgeRetrievalMode as KnowledgeRetrievalModeGenerated,
} from './generated/models';
import { apiMultipart, apiRequest } from './request';

export type KnowledgeRetrievalMode = KnowledgeRetrievalModeGenerated;

export type KnowledgeEvidencePublic = KnowledgeEvidencePublicGenerated;

export type KnowledgeEvidenceListPublic = KnowledgeEvidenceListPublicGenerated;

export function listChapterKnowledgeEvidence(
  projectId: string,
  chapterId: string,
): Promise<KnowledgeEvidenceListPublic> {
  return apiRequest<KnowledgeEvidenceListPublic>(
    `/projects/${projectId}/chapters/${chapterId}/knowledge-evidence`,
  );
}

// OpenAPI 已含 category / status / scope enum
export type KnowledgeItemPublic = KnowledgeItemPublicGenerated;

export type KnowledgeContentPublic = {
  id: string;
  title: string;
  content: string;
  content_type: string;
};

export type KnowledgeFacetCount = { key: string; count: number };

export type KnowledgeFacetsPublic = {
  scopes: KnowledgeFacetCount[];
  categories: KnowledgeFacetCount[];
};

export type ListKnowledgeParams = {
  scope?: 'system' | 'user';
  category?: string;
  status?: KnowledgeItemPublic['status'];
  q?: string;
};

export function listKnowledge(params?: ListKnowledgeParams): Promise<KnowledgeItemPublic[]> {
  const query = new URLSearchParams();
  if (params?.scope) query.set('scope', params.scope);
  if (params?.category) query.set('category', params.category);
  if (params?.status) query.set('status', params.status);
  if (params?.q?.trim()) query.set('q', params.q.trim());
  const qs = query.toString();
  return apiRequest<KnowledgeItemPublic[]>(`/knowledge${qs ? `?${qs}` : ''}`);
}

export function getKnowledgeFacets(): Promise<KnowledgeFacetsPublic> {
  return apiRequest<KnowledgeFacetsPublic>('/knowledge/facets');
}

export function getKnowledgeContent(id: string): Promise<KnowledgeContentPublic> {
  return apiRequest<KnowledgeContentPublic>(`/knowledge/${id}/content`);
}

export function uploadKnowledge(
  file: File,
  category?: string | null,
): Promise<KnowledgeItemPublic> {
  const form = new FormData();
  form.append('file', file);
  if (category) form.append('category', category);
  return apiMultipart<KnowledgeItemPublic>('/knowledge', form);
}

export function reparseKnowledge(id: string): Promise<KnowledgeItemPublic> {
  return apiRequest<KnowledgeItemPublic>(`/knowledge/${id}/reparse`, { method: 'POST' });
}

export function deleteKnowledge(id: string): Promise<null> {
  return apiRequest<null>(`/knowledge/${id}`, { method: 'DELETE' });
}

export function listKnowledgeReferences(
  id: string,
): Promise<{ items: Array<{
  kind: string;
  project_id: string;
  project_title: string;
  node_id?: string | null;
  node_title?: string | null;
}> }> {
  return apiRequest(`/knowledge/${id}/references`);
}
