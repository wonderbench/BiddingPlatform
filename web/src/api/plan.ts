/** API：plan 域（由 client.ts 桶文件统一再导出）。 */

import type {
  PlanPublic as PlanPublicGenerated,
} from './generated/models';
import { apiRequest } from './request';

export type PlanPublic = PlanPublicGenerated & {
  /** 乐观锁版本；保存时可带 expected_revision */
  revision?: number;
  generating?: boolean;
  truncated?: boolean;
  catalog_style?: string | null;
  catalog_level?: number | null;
  chapter_depths?: Record<string, number> | null;
  catalog_chapters?: string[] | null;
  char_limit?: number;
  word_length_mode?: 'fixed' | 'smart' | string | null;
  segment_word_count?: number | null;
  /** 生成失败标记 */
  failed?: boolean;
  /** 生成失败原因（如 finish_reason=length） */
  fail_reason?: string | null;
  /** 截断未发布草稿已回填到 content_md 供检查 */
  unpublished_draft?: boolean;
  /** 生成中/未发布草稿预览（非正式稿） */
  draft_preview?: string | null;
  draft_content_hash?: string | null;
  draft_revision?: number | null;
};

export function generatePlan(
  projectId: string,
  payload?: { model_ref?: string },
): Promise<{ job_id: string }> {
  return apiRequest<{ job_id: string }>(`/projects/${projectId}/plan/generate`, {
    method: 'POST',
    body: payload ?? {},
  });
}

export function getPlan(projectId: string): Promise<PlanPublic> {
  return apiRequest<PlanPublic>(`/projects/${projectId}/plan`);
}

export function savePlan(
  projectId: string,
  payload: {
    content_md: string;
    confirmed?: boolean;
    /** 当前 revision，避免覆盖并发写 */
    expected_revision: number;
    /** 失败草稿并发版本 */
    expected_draft_revision?: number;
    catalog_style?: string;
    catalog_level?: number;
    chapter_depths?: Record<string, number>;
    catalog_chapters?: string[];
  },
): Promise<PlanPublic> {
  return apiRequest<PlanPublic>(`/projects/${projectId}/plan`, {
    method: 'PUT',
    body: payload,
  });
}

export function confirmPlan(
  projectId: string,
  payload?: { acknowledge_plan_override?: boolean },
): Promise<PlanPublic> {
  return apiRequest<PlanPublic>(`/projects/${projectId}/plan/confirm`, {
    method: 'POST',
    body: payload ?? {},
  });
}
