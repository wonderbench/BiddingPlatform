import { App } from 'antd';
import { useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ApiError, confirmPlan, fetchProject, savePlan } from '../../../api/client';
import { resolveCatalogChapters } from '../../../utils/catalogChapters';
import { resolveReachedWritingStep } from '../resolveReachedWritingStep';
import { isSubstantialPlanContent } from './planHelpers';
import type { PlanData } from './usePlanData';

/** 规划确认 → 目录配置 → 进入目录步。 */
export function usePlanCatalog(id: string, p: PlanData) {
  const { message, modal } = App.useApp();
  const navigate = useNavigate();
  const [catalogOpen, setCatalogOpen] = useState(false);

  const onConfirmNext = async () => {
    if (!id) return;
    // 目录可能已由服务端任务生成；以最新项目进度为准，避免重复弹出旧配置。
    const project = await fetchProject(id).catch(() => null);
    const latestReached = project
      ? resolveReachedWritingStep(project.current_step)
      : p.reachedStep;
    if (project) p.setReachedStep(latestReached);
    if (latestReached === 'outline' || latestReached === 'write') {
      setCatalogOpen(false);
      navigate(`/bids/${id}/outline`);
      return;
    }
    if (!p.content.trim()) {
      message.warning('请先编写或生成规划内容');
      return;
    }
    // 失败/未发布草稿：须有实质正文才可进目录配置
    if ((p.failReason || p.unpublishedDraft) && !isSubstantialPlanContent(p.content)) {
      message.warning('规划未完整发布，请编辑充实正文后保存，或重新生成');
      return;
    }
    setCatalogOpen(true);
  };

  const onCatalogOk = async (values: {
    catalog_style: string;
    catalog_level: number;
    chapter_depths: Record<string, number>;
    catalog_chapters: string[];
  }) => {
    if (!id) return;
    p.setSaving(true);
    try {
      p.setCatalogStyle(values.catalog_style);
      p.setCatalogLevel(values.catalog_level);
      p.setChapterDepths(values.chapter_depths);
      await savePlan(id, {
        content_md: p.content,
        expected_revision: p.planRevision,
        ...(p.unpublishedDraft && p.draftRevision != null
          ? { expected_draft_revision: p.draftRevision }
          : {}),
        catalog_style: values.catalog_style,
        catalog_level: values.catalog_level,
        chapter_depths: values.chapter_depths,
        catalog_chapters: values.catalog_chapters,
      });
      p.setSavedContent(p.content);
      try {
        await confirmPlan(id);
      } catch (err) {
        if (err instanceof ApiError && err.code === 40051) {
          const ok = await new Promise<boolean>((resolve) => {
            modal.confirm({
              title: '规划结构不完整',
              content: `${err.message} 仍要进入目录？此次覆盖将被审计记录。`,
              okText: '仍要进入',
              cancelText: '返回修改',
              onOk: () => resolve(true),
              onCancel: () => resolve(false),
            });
          });
          if (!ok) return;
          await confirmPlan(id, { acknowledge_plan_override: true });
        } else {
          throw err;
        }
      }
      setCatalogOpen(false);
      navigate(`/bids/${id}/outline`);
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '无法进入下一步';
      message.error(msg);
    } finally {
      p.setSaving(false);
    }
  };

  const catalogChapters = useMemo(
    () =>
      resolveCatalogChapters({
        basisMode: p.basisMode,
        scoreNames: p.scoreItems.map((s) => s.name),
        catalogLines: p.catalogLines,
        planMd: p.content,
      }),
    [p.basisMode, p.scoreItems, p.catalogLines, p.content],
  );

  return { catalogOpen, setCatalogOpen, catalogChapters, onConfirmNext, onCatalogOk };
}
