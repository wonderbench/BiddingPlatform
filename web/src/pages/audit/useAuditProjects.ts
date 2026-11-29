import { message } from 'antd';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ApiError,
  getAuditProject,
  listAuditProjects,
  pollJobUntilDone,
  type AuditProjectPublic,
} from '../../api/client';

/** 质检项目列表、选中项、深链加载与进行中 Job 的轮询恢复。 */
export function useAuditProjects(deepLinkId: string | null) {
  const [projects, setProjects] = useState<AuditProjectPublic[]>([]);
  const [listLoading, setListLoading] = useState(true);
  const [selectedId, setSelectedId] = useState<string | null>(deepLinkId);
  const [busy, setBusy] = useState(false);

  const mergeProject = useCallback((updated: AuditProjectPublic) => {
    setProjects((prev) => {
      const idx = prev.findIndex((p) => p.id === updated.id);
      if (idx < 0) return [updated, ...prev];
      const next = [...prev];
      next[idx] = updated;
      return next;
    });
  }, []);

  const refreshList = useCallback(async () => {
    try {
      const rows = await listAuditProjects();
      setProjects(rows);
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '加载质检项目失败';
      message.error(msg);
    } finally {
      setListLoading(false);
    }
  }, []);

  useEffect(() => {
    // 经微任务调度，保证 setState 发生在异步回调而非 effect 同步段
    void Promise.resolve().then(refreshList);
  }, [refreshList]);

  // 深链 ?id=：列表加载后自动选中；若列表暂无则拉取详情并并入
  const [prevDeepLinkId, setPrevDeepLinkId] = useState(deepLinkId);
  if (deepLinkId !== prevDeepLinkId) {
    setPrevDeepLinkId(deepLinkId);
    if (deepLinkId) setSelectedId(deepLinkId);
  }

  useEffect(() => {
    if (!deepLinkId) return;
    if (listLoading) return;
    if (projects.some((p) => p.id === deepLinkId)) return;
    void (async () => {
      try {
        const row = await getAuditProject(deepLinkId);
        mergeProject(row);
      } catch (err) {
        const msg = err instanceof ApiError ? err.message : '深链质检项目不可用';
        message.error(msg);
      }
    })();
  }, [deepLinkId, listLoading, projects, mergeProject]);

  const selected = useMemo(
    () => projects.find((p) => p.id === selectedId) ?? null,
    [projects, selectedId],
  );

  // 刷新后若有进行中的 extract/check Job，自动重挂轮询
  const resumedJobsRef = useRef<Set<string>>(new Set());
  useEffect(() => {
    if (listLoading || !selected) return;
    const jobId =
      selected.status === 'parsing'
        ? selected.extract_job_id
        : selected.status === 'checking'
          ? selected.check_job_id
          : null;
    if (!jobId || resumedJobsRef.current.has(jobId)) return;
    resumedJobsRef.current.add(jobId);
    let cancelled = false;
    setBusy(true);
    void (async () => {
      try {
        const job = await pollJobUntilDone(jobId, { timeoutMs: 300_000 });
        if (cancelled) return;
        const parsed = await getAuditProject(selected.id);
        mergeProject(parsed);
        if (job.status === 'failed') {
          message.error(job.error || '任务失败');
        }
      } catch (err) {
        if (!cancelled) {
          message.error(err instanceof ApiError ? err.message : '恢复任务失败');
        }
      } finally {
        if (!cancelled) setBusy(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [listLoading, selected, mergeProject]);

  return {
    projects,
    setProjects,
    listLoading,
    selectedId,
    setSelectedId,
    selected,
    busy,
    setBusy,
    mergeProject,
    refreshList,
  };
}
