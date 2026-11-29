import { useEffect, useState } from 'react';
import { fetchProject } from '../../api/client';
import type { WritingStep } from '../../layouts/WritingShell';
import { resolveReachedWritingStep } from './resolveReachedWritingStep';

/** 从服务端项目步骤恢复写标步骤条的可访问边界。 */
export function useWritingReachedStep(projectId: string | undefined): WritingStep {
  // 结果绑定其所属项目：换项目后在请求返回前自然回落为提取页，无需在 effect 里复位
  const [resolved, setResolved] = useState<{ projectId: string; step: WritingStep } | null>(null);

  useEffect(() => {
    if (!projectId) return;
    let cancelled = false;
    void fetchProject(projectId)
      .then((project) => {
        if (!cancelled) {
          setResolved({ projectId, step: resolveReachedWritingStep(project.current_step) });
        }
      })
      .catch(() => {
        // 获取失败时保持提取页，不放宽导航门禁。
      });
    return () => {
      cancelled = true;
    };
  }, [projectId]);

  return projectId && resolved?.projectId === projectId ? resolved.step : 'extract';
}
