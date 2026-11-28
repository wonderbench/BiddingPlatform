/** API：outline 域（由 client.ts 桶文件统一再导出）。 */

import type {
  OutlineNodePublic as OutlineNodePublicGenerated,
  OutlineTreePublic as OutlineTreePublicGenerated,
} from './generated/models';
import { apiRequest } from './request';

export type OutlineNodePublic = OutlineNodePublicGenerated;
export type OutlineTreePublic = OutlineTreePublicGenerated;

export function generateOutline(
  projectId: string,
  payload?: { model_ref?: string },
): Promise<{ job_id: string }> {
  return apiRequest<{ job_id: string }>(`/projects/${projectId}/outline/generate`, {
    method: 'POST',
    body: payload ?? {},
  });
}

export function generateOutlinePipeline(
  projectId: string,
  payload?: { model_ref?: string; include_alloc?: boolean },
): Promise<{ job_id: string }> {
  return apiRequest<{ job_id: string }>(`/projects/${projectId}/outline/pipeline`, {
    method: 'POST',
    body: payload ?? {},
  });
}

export type OutlineAiExpandPayload = {
  mode: 'add_child' | 'add_sibling';
  node_id: string;
  user_require?: string;
  catalog_style?: string | null;
  max_depth?: number;
  count?: number;
  model_ref?: string;
};

export type OutlineAiOptimizePayload = {
  node_id: string;
  user_require: string;
  catalog_style?: string | null;
  model_ref?: string;
};

export type OutlineAiDiffPayload = {
  node_id?: string | null;
  user_require?: string;
  catalog_style?: string | null;
  start_level?: number | null;
  model_ref?: string;
};

export type OutlineAiPreviewNode = {
  title: string;
  level: number;
  children?: OutlineAiPreviewNode[];
  sort?: number;
};

export type OutlineAiJobResult = {
  action: 'add_child' | 'add_sibling' | 'optimize' | 'diff';
  node_id?: string | null;
  nodes?: OutlineAiPreviewNode[];
};

export function outlineAiExpand(
  projectId: string,
  payload: OutlineAiExpandPayload,
): Promise<{ job_id: string }> {
  return apiRequest<{ job_id: string }>(`/projects/${projectId}/outline/ai/expand`, {
    method: 'POST',
    body: payload,
  });
}

export function outlineAiOptimize(
  projectId: string,
  payload: OutlineAiOptimizePayload,
): Promise<{ job_id: string }> {
  return apiRequest<{ job_id: string }>(`/projects/${projectId}/outline/ai/optimize`, {
    method: 'POST',
    body: payload,
  });
}

export function outlineAiDiff(
  projectId: string,
  payload: OutlineAiDiffPayload,
): Promise<{ job_id: string }> {
  return apiRequest<{ job_id: string }>(`/projects/${projectId}/outline/ai/diff`, {
    method: 'POST',
    body: payload,
  });
}

export type OutlineDirectionPublic = {
  id: string;
  sort: number;
  title: string;
  content_md: string;
  catalog_style?: string | null;
  catalog_level?: number | null;
  extra_require?: string | null;
  preview_json?: string | null;
};

export type OutlineDirectionUpdatePayload = {
  title?: string;
  content_md?: string;
  sort?: number;
  catalog_style?: string;
  catalog_level?: number;
  extra_require?: string;
};

export type OutlineDirectionPreviewPayload = {
  catalog_style?: string;
  catalog_level?: number;
  extra_require?: string;
  model_ref?: string;
};

export type OutlineDirectionApplyPreviewResponse = {
  direction: OutlineDirectionPublic;
  outline: OutlineTreePublic;
};

export type OutlineDirectionListPublic = {
  project_id: string;
  items: OutlineDirectionPublic[];
};

export function listOutlineDirections(
  projectId: string,
): Promise<OutlineDirectionListPublic> {
  return apiRequest<OutlineDirectionListPublic>(`/projects/${projectId}/outline/directions`);
}

export function generateOutlineDirections(
  projectId: string,
  payload?: { model_ref?: string },
): Promise<{ job_id: string }> {
  return apiRequest<{ job_id: string }>(`/projects/${projectId}/outline/directions/generate`, {
    method: 'POST',
    body: payload ?? {},
  });
}

export function updateOutlineDirection(
  projectId: string,
  directionId: string,
  payload: OutlineDirectionUpdatePayload,
): Promise<OutlineDirectionPublic> {
  return apiRequest<OutlineDirectionPublic>(
    `/projects/${projectId}/outline/directions/${directionId}`,
    { method: 'PUT', body: payload },
  );
}

export function deleteOutlineDirection(
  projectId: string,
  directionId: string,
): Promise<OutlineDirectionListPublic> {
  return apiRequest<OutlineDirectionListPublic>(
    `/projects/${projectId}/outline/directions/${directionId}`,
    { method: 'DELETE' },
  );
}

export function regenerateOutlineDirection(
  projectId: string,
  directionId: string,
  payload?: { model_ref?: string },
): Promise<{ job_id: string }> {
  return apiRequest<{ job_id: string }>(
    `/projects/${projectId}/outline/directions/${directionId}/regenerate`,
    { method: 'POST', body: payload ?? {} },
  );
}

export function previewOutlineDirectionChapter(
  projectId: string,
  directionId: string,
  payload?: OutlineDirectionPreviewPayload,
): Promise<{ job_id: string }> {
  return apiRequest<{ job_id: string }>(
    `/projects/${projectId}/outline/directions/${directionId}/preview`,
    { method: 'POST', body: payload ?? {} },
  );
}

export function applyOutlineDirectionPreview(
  projectId: string,
  directionId: string,
  payload: OutlineDirectionUpdatePayload,
): Promise<OutlineDirectionApplyPreviewResponse> {
  return apiRequest<OutlineDirectionApplyPreviewResponse>(
    `/projects/${projectId}/outline/directions/${directionId}/apply-preview`,
    { method: 'POST', body: payload },
  );
}

export function getOutline(projectId: string): Promise<OutlineTreePublic> {
  return apiRequest<OutlineTreePublic>(`/projects/${projectId}/outline`);
}

export function saveOutline(
  projectId: string,
  payload: {
    nodes: Array<{
      id?: string;
      parent_id?: string | null;
      title: string;
      level: number;
      target_words?: number;
      sort?: number;
      score_refs?: string[] | null;
      word_length_basis?: string | null;
      write_meta?: Record<string, unknown> | null;
    }>;
    expected_revision: number;
  },
): Promise<OutlineTreePublic> {
  return apiRequest<OutlineTreePublic>(`/projects/${projectId}/outline`, {
    method: 'PUT',
    body: payload,
  });
}

export type OutlineConfirmResult = {
  project_id: string;
  confirmed: boolean;
  job_id?: string | null;
  nodes?: OutlineNodePublic[] | null;
};

export function confirmOutline(
  projectId: string,
  payload?: {
    word_length_mode?: 'fixed' | 'smart';
    segment_word_count?: number | null;
  },
): Promise<OutlineConfirmResult> {
  return apiRequest<OutlineConfirmResult>(`/projects/${projectId}/outline/confirm`, {
    method: 'POST',
    body: payload ?? {},
  });
}

export function flattenOutlineNodes(
  nodes: OutlineNodePublic[],
  parentId: string | null = null,
): Array<{
  id: string;
  parent_id: string | null;
  title: string;
  level: number;
  target_words: number;
  sort: number;
  score_refs?: string[] | null;
  word_length_basis?: string | null;
  write_meta?: Record<string, unknown> | null;
}> {
  const out: Array<{
    id: string;
    parent_id: string | null;
    title: string;
    level: number;
    target_words: number;
    sort: number;
    score_refs?: string[] | null;
    word_length_basis?: string | null;
    write_meta?: Record<string, unknown> | null;
  }> = [];
  nodes.forEach((node, idx) => {
    out.push({
      id: node.id,
      parent_id: parentId,
      title: node.title,
      level: node.level,
      target_words: node.target_words,
      sort: node.sort ?? idx,
      // 保留 AI/手填评分映射，避免目录页保存时被静默清空
      score_refs: node.score_refs ?? null,
      word_length_basis: node.word_length_basis ?? null,
      write_meta: node.write_meta ?? null,
    });
    if (node.children?.length) {
      out.push(...flattenOutlineNodes(node.children, node.id));
    }
  });
  return out;
}
