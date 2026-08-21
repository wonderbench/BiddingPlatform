import { useEffect, useState } from 'react';
import { fetchProject } from '../../api/client';
import type { WritingStep } from '../../layouts/WritingShell';
import { resolveReachedWritingStep } from './resolveReachedWritingStep';

/** 从服务端项目步骤恢复写标步骤条的可访问边界。 */
export function useWritingReachedStep(projectId: string | undefined): WritingStep {
  const [reachedStep, setReachedStep] = useState<WritingStep>('extract');

  useEffect(() => {
    if (!projectId) {
      setReachedStep('extract');
      return;
    }
    let cancelled = false;
    setReachedStep('extract');
    void fetchProject(projectId)
      .then((project) => {
        if (!cancelled) setReachedStep(resolveReachedWritingStep(project.current_step));
      })
      .catch(() => {
        // 获取失败时保持提取页，不放宽导航门禁。
      });
    return () => {
      cancelled = true;
    };
  }, [projectId]);

  return reachedStep;
}
