import {
  CopyOutlined,
  DeleteOutlined,
  DownOutlined,
  PictureOutlined,
  ThunderboltOutlined,
  UnorderedListOutlined,
} from '@ant-design/icons';
import { Alert, App, Button, Dropdown, Space, Spin } from 'antd';
import type { Key } from 'react';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import {
  ApiError,
  cancelJob,
  fetchProject,
  flattenOutlineNodes,
  getJob,
  getOutline,
  getParseResult,
  listChapters,
  listKnowledge,
  rewriteChapter,
  waitJobTerminalViaSse,
  listAiProviders,
  writeChapters,
  type ChapterPublic,
  type JobPublic,
  type KnowledgeItemPublic,
  type OutlineNodePublic,
  type ProviderPublic,
} from '../../api/client';
import { PAGE_WORDS } from '../../components/LengthPresetModal';
import { ModelSelect } from '../../components/ModelSelect';
import { WritingDownloadMenu } from '../../components/WritingDownloadMenu';
import { ImportProposalButton } from './write/ImportProposalButton';
import { ProposalPendingDrawer } from './write/ProposalPendingDrawer';
import { WritingFooterBar, WritingShell } from '../../layouts/WritingShell';
import {
  collectLeafIds,
  collectLeafNodes,
  countContentChars,
  countLeaves,
  findOutlineNode,
  formatOutlineText,
  addChildNode,
  addSiblingAfter,
  removeNode,
  nodeHasDescendants,
} from '../../utils/outlineTreeOps';
import {
  resolveScoresByRefs,
} from '../../utils/scoreCoverage';
import { coerceScoreItems, type ScoreItem } from '../../utils/scoreItems';
import { confirmProjectRollback } from './confirmProjectRollback';
import { StaleChaptersAlert } from './write/StaleChaptersAlert';
import {
  clearJob,
  jobLengthOvershootWarning,
  jobOutcome,
  jobQualityFlagsWarning,
  jobResultErrors,
  rememberJob,
} from './jobSession';
import { WriteBodyTree } from './write/WriteBodyTree';
import { WriteChapterDrawer } from './write/WriteChapterDrawer';
import { WriteQcPanel } from './write/WriteQcPanel';
import { WriteTerminologyPanel } from './write/WriteTerminologyPanel';
import {
  WriteParagraphSettingsModal,
  type WriteParagraphSettingsSave,
} from './write/WriteParagraphSettingsModal';
import styles from './write/WritePage.module.css';
import { WriteStatsBar } from './write/WriteStatsBar';
import {
  collectDescendantLeafIds,
  loadWriteMetaMap,
  seedWriteMetaFromTree,
  type NodeWriteMeta,
} from './write/writeMeta';
import { saveWriteSettingsAndMaybeRewrite } from './write/saveWriteSettingsAndMaybeRewrite';
import { moveOutlineSibling, persistOutlineTree } from './write/writeOutlineStructure';
import { resolveWriteActiveJob } from './writeJobAttach';

/** 批量撰写可达数十分钟；须覆盖整本叶子生成。 */
const WRITE_JOB_TIMEOUT_MS = 2 * 60 * 60 * 1000;
/** 进度轮询间隔：用 summary 接口，避免高频拉全文。 */
const WRITE_PROGRESS_POLL_MS = 2000;

function isChapterDone(c: ChapterPublic | undefined): boolean {
  if (!c) return false;
  if (c.status === 'done' || c.status === 'draft') return true;
  return chapterCharCount(c) > 0;
}

function chapterCharCount(c: ChapterPublic | undefined): number {
  if (!c) return 0;
  if (typeof c.content_chars === 'number' && c.content_chars > 0) return c.content_chars;
  return countContentChars(c.content_md);
}

/** summary 轮询合并：保留本地已加载正文，用服务端 status/字数刷新进度。 */
function mergeChapterProgress(
  prev: ChapterPublic[],
  next: ChapterPublic[],
): ChapterPublic[] {
  const prevById = new Map(prev.map((c) => [c.id, c]));
  return next.map((n) => {
    const old = prevById.get(n.id);
    if (!old) return n;
    const nextHasBody = Boolean((n.content_md || '').trim());
    if (nextHasBody) return n;
    return {
      ...n,
      content_md: old.content_md,
      knowledge_hits: n.knowledge_hits?.length ? n.knowledge_hits : old.knowledge_hits,
      content_chars: n.content_chars || old.content_chars || countContentChars(old.content_md),
    };
  });
}

/** 将全文列表中的正文合并进当前章节状态（补 summary 缺口）。 */
function mergeChapterBodies(
  prev: ChapterPublic[],
  full: ChapterPublic[],
): ChapterPublic[] {
  const fullById = new Map(full.map((c) => [c.id, c]));
  return prev.map((c) => {
    const f = fullById.get(c.id);
    if (!f) return c;
    const body = (f.content_md || '').trim();
    if (!body) return { ...c, status: f.status, content_chars: f.content_chars || c.content_chars };
    return {
      ...c,
      content_md: f.content_md,
      status: f.status,
      content_chars: f.content_chars || countContentChars(f.content_md),
      knowledge_hits: f.knowledge_hits?.length ? f.knowledge_hits : c.knowledge_hits,
      version: f.version,
      model_used: f.model_used,
      updated_at: f.updated_at,
    };
  });
}

function chapterNeedsBodyHydrate(c: ChapterPublic): boolean {
  const chars =
    typeof c.content_chars === 'number' && c.content_chars > 0
      ? c.content_chars
      : 0;
  if (chars <= 0 && c.status !== 'draft' && c.status !== 'done') return false;
  return !(c.content_md || '').trim() && (chars > 0 || c.status === 'draft' || c.status === 'done');
}

function isAbortError(e: unknown): boolean {
  return (
    (e instanceof DOMException && e.name === 'AbortError') ||
    (e instanceof Error && (e.name === 'AbortError' || e.message === 'ABORTED'))
  );
}

export function WritingWritePage() {
  const { id = '' } = useParams();
  const navigate = useNavigate();
  const { message, modal } = App.useApp();
  const [projectTitle, setProjectTitle] = useState('');
  const [tree, setTree] = useState<OutlineNodePublic[]>([]);
  const [outlineRevision, setOutlineRevision] = useState(1);
  const [chapters, setChapters] = useState<ChapterPublic[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [writing, setWriting] = useState(false);
  const [modelRef, setModelRef] = useState<string | undefined>();
  const [providers, setProviders] = useState<ProviderPublic[]>([]);

  useEffect(() => {
    void listAiProviders()
      .then(setProviders)
      .catch(() => setProviders([]));
  }, []);

  const [expandedKeys, setExpandedKeys] = useState<Key[]>([]);
  const [scoreItems, setScoreItems] = useState<ScoreItem[]>([]);
  const [knowledgeIds, setKnowledgeIds] = useState<string[]>([]);
  const [knowledgeOptions, setKnowledgeOptions] = useState<KnowledgeItemPublic[]>([]);
  const [knowledgePolicyBusy, setKnowledgePolicyBusy] = useState(false);
  const [drawerNodeId, setDrawerNodeId] = useState<string | null>(null);
  const [settingsNodeId, setSettingsNodeId] = useState<string | null>(null);
  /** edit=树行设置；rewrite=编辑栏先设后编 */
  const [settingsMode, setSettingsMode] = useState<'edit' | 'rewrite'>('edit');
  const [writeMeta, setWriteMeta] = useState<Map<string, NodeWriteMeta>>(() => new Map());
  const [settingsSaving, setSettingsSaving] = useState(false);
  const [openImagesToken, setOpenImagesToken] = useState(0);
  const activeIdRef = useRef<string | null>(null);
  const waitAbortRef = useRef<AbortController | null>(null);
  const currentJobIdRef = useRef<string | null>(null);
  /** 递增代数：终止后旧 runWriteJob.finally 不得清掉新一轮 writing */
  const writeEpochRef = useRef(0);
  /** 已安排补拉正文的章节，避免 summary 轮询重复打全文接口 */
  const bodyHydratePendingRef = useRef(new Set<string>());
  const recoveringRef = useRef(false);
  /** 部分失败时保留错误条，避免被成功 toast 冲掉 */
  const [partialErrors, setPartialErrors] = useState<string[]>([]);
  /** 已请求取消、等待服务端落到终态 */
  const [stopping, setStopping] = useState(false);

  useEffect(() => {
    activeIdRef.current = drawerNodeId;
  }, [drawerNodeId]);

  const chapterByNode = useMemo(() => {
    const m = new Map<string, ChapterPublic>();
    for (const c of chapters) m.set(c.outline_node_id, c);
    return m;
  }, [chapters]);

  const load = useCallback(async () => {
    if (!id) return;
    setLoading(true);
    setError(null);
    try {
      const [outline, data, project, kb] = await Promise.all([
        getOutline(id),
        listChapters(id),
        fetchProject(id),
        listKnowledge(),
      ]);
      setTree(outline.nodes);
      setOutlineRevision(outline.revision ?? 1);
      setChapters(data.chapters);
      setProjectTitle(project.title || '方案正文');
      setKnowledgeIds(project.knowledge_ids ?? []);
      setKnowledgeOptions(kb.filter((it) => it.status === 'ready'));
      setExpandedKeys(flattenOutlineNodes(outline.nodes).map((n) => n.id));
      // 库字段优先；sessionStorage 仅补缺
      setWriteMeta(seedWriteMetaFromTree(outline.nodes, loadWriteMetaMap(id)));
      try {
        const parse = await getParseResult(id);
        setScoreItems(coerceScoreItems(parse.scores));
      } catch {
        setScoreItems([]);
      }
    } catch (e) {
      setError(e instanceof ApiError ? e.message : '加载正文失败');
    } finally {
      setLoading(false);
    }
  }, [id]);

  useEffect(() => {
    void load();
  }, [load]);

  const reportWriteJobResult = (job: JobPublic) => {
    if (job.status === 'cancelled') {
      message.info('已取消编写');
      setPartialErrors([]);
      return;
    }
    if (job.status === 'failed') {
      message.error(job.error || '编写失败');
      setPartialErrors([]);
      return;
    }
    const errors = jobResultErrors(job);
    const outcome = jobOutcome(job);
    if (outcome === 'succeeded_with_errors' || errors.length > 0) {
      setPartialErrors(errors);
      const preview = errors.slice(0, 3).join('；');
      const more = errors.length > 3 ? `等 ${errors.length} 处` : '';
      message.warning(
        errors.length
          ? `部分章节未生成成功：${preview}${more}`
          : '部分章节未生成成功，请检查后重试',
      );
      return;
    }
    setPartialErrors([]);
    const lengthWarn = jobLengthOvershootWarning(job);
    const qualityWarn = jobQualityFlagsWarning(job);
    if (lengthWarn) {
      message.warning(lengthWarn);
    } else if (qualityWarn) {
      message.warning(qualityWarn);
    } else {
      message.success('编写完成');
    }
    if (lengthWarn && qualityWarn) {
      message.info(qualityWarn);
    }
  };

  const waitWriteJobWithPoll = useCallback(
    async (jobId: string, timeoutMs: number): Promise<JobPublic> => {
      const ac = new AbortController();
      waitAbortRef.current = ac;
      currentJobIdRef.current = jobId;
      if (id) rememberJob('write', id, jobId);

      const hydrateMissingBodies = (merged: ChapterPublic[]) => {
        if (!id || ac.signal.aborted) return;
        const needIds = merged
          .filter(chapterNeedsBodyHydrate)
          .map((c) => c.id)
          .filter((cid) => !bodyHydratePendingRef.current.has(cid));
        if (needIds.length === 0) return;
        for (const cid of needIds) bodyHydratePendingRef.current.add(cid);
        void listChapters(id)
          .then((full) => {
            if (ac.signal.aborted) return;
            setChapters((prev) => mergeChapterBodies(prev, full.chapters));
            for (const c of full.chapters) {
              if ((c.content_md || '').trim()) bodyHydratePendingRef.current.delete(c.id);
            }
            // 仍无正文的允许后续轮询重试
            for (const cid of needIds) {
              const row = full.chapters.find((c) => c.id === cid);
              if (!row || !(row.content_md || '').trim()) {
                bodyHydratePendingRef.current.delete(cid);
              }
            }
          })
          .catch(() => {
            for (const cid of needIds) bodyHydratePendingRef.current.delete(cid);
          });
      };

      const refreshProgress = () => {
        if (!id || ac.signal.aborted) return;
        void listChapters(id, { summary: true })
          .then((data) => {
            if (ac.signal.aborted) return;
            setChapters((prev) => {
              const merged = mergeChapterProgress(prev, data.chapters);
              hydrateMissingBodies(merged);
              return merged;
            });
          })
          .catch(() => {
            /* 轮询失败忽略 */
          });
      };
      const timer = window.setInterval(refreshProgress, WRITE_PROGRESS_POLL_MS);

      const abortPromise = new Promise<never>((_, reject) => {
        const onAbort = () => {
          reject(new DOMException('Aborted', 'AbortError'));
        };
        if (ac.signal.aborted) onAbort();
        else ac.signal.addEventListener('abort', onAbort, { once: true });
      });

      try {
        try {
          const viaSse = await Promise.race([
            waitJobTerminalViaSse(jobId, {
              timeoutMs,
              onUpdate: () => refreshProgress(),
            }),
            abortPromise,
          ]);
          if (
            viaSse.status === 'succeeded' ||
            viaSse.status === 'failed' ||
            viaSse.status === 'cancelled'
          ) {
            return viaSse;
          }
        } catch (e) {
          if (isAbortError(e)) throw e;
          /* SSE 不可用时回退轮询 */
        }
        if (ac.signal.aborted) {
          throw new DOMException('Aborted', 'AbortError');
        }
        const intervalMs = WRITE_PROGRESS_POLL_MS;
        const started = Date.now();
        for (;;) {
          if (ac.signal.aborted) {
            throw new DOMException('Aborted', 'AbortError');
          }
          const job = await getJob(jobId);
          if (!ac.signal.aborted) refreshProgress();
          if (
            job.status === 'succeeded' ||
            job.status === 'failed' ||
            job.status === 'cancelled'
          ) {
            return job;
          }
          if (Date.now() - started > timeoutMs) {
            throw new ApiError('任务超时，请稍后重试或改用手动编辑保存', 40810, 408);
          }
          await Promise.race([
            new Promise<void>((r) => window.setTimeout(r, intervalMs)),
            abortPromise,
          ]);
        }
      } finally {
        window.clearInterval(timer);
        if (waitAbortRef.current === ac) waitAbortRef.current = null;
        // 仅当本轮仍是当前 Job 时清理，避免终止后「继续生成」被旧 wait 清掉会话
        if (currentJobIdRef.current === jobId) {
          currentJobIdRef.current = null;
          if (id) clearJob('write', id);
        }
      }
    },
    [id],
  );

  // 进页恢复：session 或服务端活跃 write/rewrite Job
  useEffect(() => {
    if (!id || recoveringRef.current) return;
    let cancelled = false;
    void (async () => {
      const job = await resolveWriteActiveJob(id);
      if (!job || cancelled) return;
      recoveringRef.current = true;
      const epoch = ++writeEpochRef.current;
      setWriting(true);
      try {
        const done = await waitWriteJobWithPoll(job.id, WRITE_JOB_TIMEOUT_MS);
        if (cancelled) return;
        reportWriteJobResult(done);
        await load();
      } catch (e) {
        if (!cancelled && !isAbortError(e)) {
          message.error(e instanceof ApiError ? e.message : '恢复编写任务失败');
        }
      } finally {
        if (!cancelled && writeEpochRef.current === epoch) setWriting(false);
        recoveringRef.current = false;
      }
    })();
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- 进页一次性挂接
  }, [id]);

  const stopWaiting = () => {
    const jobId = currentJobIdRef.current;
    // 作废进行中的 wait / runWriteJob.finally，避免随后「继续生成」被旧回调清掉 writing
    writeEpochRef.current += 1;
    waitAbortRef.current?.abort();
    setWriting(false);
    if (!jobId) {
      message.info('已停止等待生成结果');
      return;
    }
    setStopping(true);
    void (async () => {
      let terminal: 'cancelled' | 'failed' | 'succeeded' | null = null;
      try {
        await cancelJob(jobId);
        const deadline = Date.now() + 90_000;
        while (Date.now() < deadline) {
          const job = await getJob(jobId);
          if (
            job.status === 'cancelled' ||
            job.status === 'failed' ||
            job.status === 'succeeded'
          ) {
            terminal = job.status;
            break;
          }
          await new Promise<void>((r) => window.setTimeout(r, 500));
        }
      } catch {
        /* 取消/轮询失败不阻断解锁 */
      } finally {
        if (id) clearJob('write', id);
        if (currentJobIdRef.current === jobId) currentJobIdRef.current = null;
        setStopping(false);
        if (id) {
          void listChapters(id)
            .then((data) => setChapters(data.chapters))
            .catch(() => undefined);
        }
        if (terminal === 'cancelled') {
          message.info('已终止生成，可继续生成未完成章节');
        } else if (terminal === 'succeeded') {
          message.info('生成已完成（终止请求到达时任务已结束）');
        } else if (terminal === 'failed') {
          message.warning('生成已结束（失败），可继续生成未完成章节');
        } else {
          message.warning('终止请求已发送，请稍后刷新确认章节状态');
        }
      }
    })();
  };

  const leaves = useMemo(() => collectLeafNodes(tree), [tree]);

  const stats = useMemo(() => {
    const leafCount = countLeaves(tree);
    let targetWords = 0;
    let generatedWords = 0;
    let doneLeafCount = 0;
    for (const leaf of leaves) {
      targetWords += leaf.target_words || 0;
      const ch = chapterByNode.get(leaf.id);
      generatedWords += chapterCharCount(ch);
      if (isChapterDone(ch)) doneLeafCount += 1;
    }
    const progressPct = leafCount ? Math.round((doneLeafCount / leafCount) * 100) : 0;
    return {
      targetWords,
      targetPages: targetWords <= 0 ? 0 : Math.ceil(targetWords / PAGE_WORDS),
      generatedWords,
      generatedPages: generatedWords <= 0 ? 0 : Math.ceil(generatedWords / PAGE_WORDS),
      leafCount,
      doneLeafCount,
      progressPct,
    };
  }, [tree, leaves, chapterByNode]);

  const showContinue =
    !writing &&
    !stopping &&
    stats.leafCount > 0 &&
    stats.doneLeafCount > 0 &&
    stats.doneLeafCount < stats.leafCount;
  const showRegenerate =
    !writing && !stopping && stats.leafCount > 0 && stats.doneLeafCount >= stats.leafCount;

  const batchFooterLabel = showRegenerate
    ? '重新生成'
    : showContinue
      ? '继续生成'
      : '批量生成';

  const keysToShowLevel = useCallback(
    (maxVisibleLevel: number) =>
      flattenOutlineNodes(tree)
        .filter((n) => n.level < maxVisibleLevel)
        .map((n) => n.id),
    [tree],
  );

  const drawerChapter = drawerNodeId ? chapterByNode.get(drawerNodeId) ?? null : null;
  const drawerScores = useMemo(() => {
    if (!drawerNodeId) return [] as ScoreItem[];
    const node = findOutlineNode(tree, drawerNodeId);
    return resolveScoresByRefs(scoreItems, node?.score_refs);
  }, [drawerNodeId, tree, scoreItems]);

  const settingsNode = settingsNodeId ? findOutlineNode(tree, settingsNodeId) : null;
  const settingsIsLeaf = Boolean(settingsNode && !settingsNode.children?.length);
  const settingsInitialMeta = useMemo(() => {
    if (!settingsNode) return null;
    if (settingsIsLeaf) return writeMeta.get(settingsNode.id) ?? null;
    const firstLeafId = collectDescendantLeafIds(settingsNode)[0];
    return (
      (firstLeafId ? writeMeta.get(firstLeafId) : null) ??
      writeMeta.get(settingsNode.id) ??
      null
    );
  }, [settingsNode, settingsIsLeaf, writeMeta]);

  const runWriteJob = async (opts?: { nodeIds?: string[]; force?: boolean }) => {
    if (!id) return;
    if (stopping) {
      message.warning('正在终止上一轮生成，请稍后再试');
      return;
    }
    if (knowledgePolicyBusy || settingsSaving) {
      message.warning('知识策略保存中，请稍后再生成');
      return;
    }
    const epoch = ++writeEpochRef.current;
    setWriting(true);
    setPartialErrors([]);
    try {
      const { job_id } = await writeChapters(id, {
        ...(opts?.nodeIds ? { node_ids: opts.nodeIds } : {}),
        ...(opts?.force ? { force: true } : {}),
        ...(modelRef ? { model_ref: modelRef } : {}),
      });
      const job = await waitWriteJobWithPoll(job_id, WRITE_JOB_TIMEOUT_MS);
      reportWriteJobResult(job);
      await load();
    } catch (e) {
      if (isAbortError(e)) return;
      message.error(e instanceof ApiError ? e.message : '编写失败');
    } finally {
      if (writeEpochRef.current === epoch) setWriting(false);
    }
  };

  const startBatchAll = () => {
    if (showRegenerate) {
      modal.confirm({
        title: '重新生成',
        content: '将覆盖全部已有正文并重新生成，确认继续？',
        okText: '重新生成',
        okButtonProps: { danger: true },
        // 勿 return 长任务 Promise：antd 会一直 loading 到 Job 结束
        onOk: () => {
          void runWriteJob({ force: true });
        },
      });
      return;
    }
    modal.confirm({
      title: showContinue ? '继续生成' : '批量生成',
      content: '将为未完成的正文节点生成内容，已有正文默认跳过。确认开始？',
      onOk: () => {
        void runWriteJob();
      },
    });
  };

  const startBatchBranch = (nodeId: string) => {
    const node = findOutlineNode(tree, nodeId);
    if (!node) return;
    const leafIds = collectLeafIds(node);
    modal.confirm({
      title: '批量生成本枝',
      content: `将生成「${node.title}」下 ${leafIds.length} 个正文节点（已有正文默认跳过）。`,
      onOk: () => {
        void runWriteJob({ nodeIds: leafIds });
      },
    });
  };

  const generateLeaf = async (nodeId: string) => {
    if (!id) return;
    if (stopping) {
      message.warning('正在终止上一轮生成，请稍后再试');
      return;
    }
    if (knowledgePolicyBusy || settingsSaving) {
      message.warning('知识策略保存中，请稍后再生成');
      return;
    }
    const chapter = chapterByNode.get(nodeId);
    if (chapter && isChapterDone(chapter)) {
      const epoch = ++writeEpochRef.current;
      setWriting(true);
      try {
        const { job_id } = await rewriteChapter(id, chapter.id, modelRef ? { model_ref: modelRef } : undefined);
        const job = await waitWriteJobWithPoll(job_id, WRITE_JOB_TIMEOUT_MS);
        if (job.status === 'cancelled') {
          message.info('已取消重写');
        } else if (job.status === 'failed') {
          message.error(job.error || '重写失败');
        } else {
          message.success('本段已重写');
        }
        await load();
      } catch (e) {
        if (isAbortError(e)) return;
        message.error(e instanceof ApiError ? e.message : '生成本段失败');
      } finally {
        if (writeEpochRef.current === epoch) setWriting(false);
      }
      return;
    }
    await runWriteJob({ nodeIds: [nodeId] });
  };

  const rewriteDrawer = () => {
    if (!drawerNodeId) return;
    setSettingsMode('rewrite');
    setSettingsNodeId(drawerNodeId);
  };

  const onSaveSettings = async (payload: WriteParagraphSettingsSave) => {
    if (!id) return;
    const mode = settingsMode;
    setSettingsSaving(true);
    try {
      await saveWriteSettingsAndMaybeRewrite(payload, {
        projectId: id,
        tree,
        outlineRevision,
        writeMeta,
        chapterByNode,
        settingsMode: mode,
        findOutlineNode,
        setTree,
        setOutlineRevision,
        setWriteMeta,
        waitWriteJob: waitWriteJobWithPoll,
        runWriteJob,
        load,
        isAbortError,
        setWriting,
        message,
      });
      setSettingsNodeId(null);
      setSettingsMode('edit');
    } catch (e) {
      message.error(e instanceof ApiError ? e.message : '保存设置失败');
    } finally {
      setSettingsSaving(false);
    }
  };

  const onCopyOutline = async () => {
    const text = formatOutlineText(tree);
    if (!text) {
      message.warning('暂无目录可复制');
      return;
    }
    try {
      await navigator.clipboard.writeText(text);
      message.success('目录已复制');
    } catch {
      message.error('复制失败');
    }
  };

  const applyPersistedTree = async (nextTree: OutlineNodePublic[]) => {
    if (!id) return;
    const { nodes, chapters, revision } = await persistOutlineTree(id, nextTree, outlineRevision);
    setTree(nodes);
    setOutlineRevision(revision);
    setChapters(chapters);
    setWriteMeta(seedWriteMetaFromTree(nodes, loadWriteMetaMap(id)));
  };

  const onAddSibling = (nodeId: string) => {
    if (!id) return;
    const next = addSiblingAfter(tree, nodeId);
    void applyPersistedTree(next).catch((e) =>
      message.error(e instanceof ApiError ? e.message : '保存目录失败'),
    );
  };

  const onAddChild = (nodeId: string) => {
    if (!id) return;
    const next = addChildNode(tree, nodeId);
    setExpandedKeys((prev) => (prev.includes(nodeId) ? prev : [...prev, nodeId]));
    void applyPersistedTree(next).catch((e) =>
      message.error(e instanceof ApiError ? e.message : '保存目录失败'),
    );
  };

  const onMoveSibling = (nodeId: string, dir: 'up' | 'down') => {
    if (!id) return;
    const next = moveOutlineSibling(tree, nodeId, dir);
    if (next === tree) {
      message.warning(dir === 'up' ? '已在最前' : '已在最后');
      return;
    }
    void applyPersistedTree(next).catch((e) =>
      message.error(e instanceof ApiError ? e.message : '保存目录失败'),
    );
  };

  const onDeleteNode = (nodeId: string) => {
    if (!id) return;
    const node = findOutlineNode(tree, nodeId);
    if (!node) return;
    const isLeaf = !node.children?.length;
    const leafHits = isLeaf ? [node] : collectLeafNodes(node.children ?? []);
    const hasBody = leafHits.some(
      (n) => countContentChars(chapterByNode.get(n.id)?.content_md) > 0,
    );
    const hasKids = nodeHasDescendants(tree, nodeId);

    const run = () => {
      const next = removeNode(tree, nodeId);
      void applyPersistedTree(next)
        .then(() => {
          if (drawerNodeId === nodeId || leafHits.some((n) => n.id === drawerNodeId)) {
            setDrawerNodeId(null);
          }
          message.success('已删除');
        })
        .catch((e) => message.error(e instanceof ApiError ? e.message : '删除失败'));
    };

    if (hasBody) {
      modal.confirm({
        title: '删除节点',
        content: isLeaf
          ? '该节点已有正文，删除后正文可能丢失，是否继续？'
          : '子节点中已有正文，删除后正文可能丢失，是否继续？',
        okText: '删除',
        okButtonProps: { danger: true },
        onOk: run,
      });
      return;
    }
    if (hasKids) {
      modal.confirm({
        title: '删除节点',
        content: '将同时删除其下所有子节点，是否继续？',
        okText: '删除',
        okButtonProps: { danger: true },
        onOk: run,
      });
      return;
    }
    run();
  };

  const onSupplementImages = () => {
    if (leaves.length === 0) {
      message.warning('暂无正文节点');
      return;
    }
    if (!drawerNodeId) {
      const withContent = leaves.find(
        (l) => countContentChars(chapterByNode.get(l.id)?.content_md) > 0,
      );
      setDrawerNodeId(withContent?.id ?? leaves[0].id);
    }
    setOpenImagesToken((t) => t + 1);
  };

  if (loading && !tree.length && !chapters.length) {
    return (
      <WritingShell step="write" bidId={id} reached="write">
        <div style={{ padding: 48, textAlign: 'center' }}>
          <Spin />
        </div>
      </WritingShell>
    );
  }

  const openLeaf = (nodeId: string) => {
    setDrawerNodeId(nodeId);
    const ch = chapterByNode.get(nodeId);
    if (
      id &&
      ch &&
      chapterNeedsBodyHydrate(ch) &&
      !bodyHydratePendingRef.current.has(ch.id)
    ) {
      bodyHydratePendingRef.current.add(ch.id);
      void listChapters(id)
        .then((full) => {
          setChapters((prev) => mergeChapterBodies(prev, full.chapters));
          bodyHydratePendingRef.current.delete(ch.id);
        })
        .catch(() => {
          bodyHydratePendingRef.current.delete(ch.id);
        });
    }
  };

  return (
    <WritingShell
      step="write"
      bidId={id}
      reached="write"
      footer={
        <WritingFooterBar
          left={
            <Dropdown
              menu={{
                items: [
                  {
                    key: 'outline',
                    label: '生成方案目录',
                    onClick: () => {
                      if (!id) return;
                      confirmProjectRollback({
                        projectId: id,
                        to: 'outline',
                        onDone: () => navigate(`/bids/${id}/outline`),
                        message,
                        modal,
                      });
                    },
                  },
                ],
              }}
            >
              <Button icon={<DownOutlined />} disabled={writing || stopping}>
                回退
              </Button>
            </Dropdown>
          }
          center={
            writing ? (
              <Button danger size="large" onClick={stopWaiting} disabled={stopping}>
                终止
              </Button>
            ) : stopping ? (
              <Button size="large" loading disabled>
                正在终止…
              </Button>
            ) : (
              <Space>
                <ImportProposalButton
                  projectId={id}
                  disabled={writing || stopping}
                  onImported={() => void load()}
                />
                <ProposalPendingDrawer
                  projectId={id}
                  tree={tree}
                  chapterByNode={chapterByNode}
                  disabled={writing || stopping}
                  onChanged={() => void load()}
                />
                <ModelSelect
                  providers={providers}
                  value={modelRef}
                  onChange={(v) => setModelRef(v || undefined)}
                  size="middle"
                  placeholder="默认模型"
                  style={{ width: 200 }}
                />
                <Button
                  type="primary"
                  size="large"
                  icon={<ThunderboltOutlined />}
                  disabled={leaves.length === 0 || knowledgePolicyBusy || settingsSaving}
                  onClick={startBatchAll}
                >
                  {batchFooterLabel}
                </Button>
              </Space>
            )
          }
          right={
            <Button type="primary" onClick={() => navigate(`/bids/${id}/export`)}>
              去导出
            </Button>
          }
        />
      }
    >
      {error ? <Alert type="error" message={error} style={{ marginBottom: 12 }} /> : null}
      {partialErrors.length > 0 ? (
        <Alert
          type="warning"
          showIcon
          closable
          onClose={() => setPartialErrors([])}
          style={{ marginBottom: 12 }}
          message="部分章节未生成成功"
          description={
            <ul style={{ margin: 0, paddingLeft: 18 }}>
              {partialErrors.slice(0, 8).map((e) => (
                <li key={e}>{e}</li>
              ))}
              {partialErrors.length > 8 ? <li>…共 {partialErrors.length} 处</li> : null}
            </ul>
          }
        />
      ) : null}
      {id ? (
        <div style={{ marginBottom: 12 }}>
          <StaleChaptersAlert projectId={id} chapters={chapters} disabled={writing} onDone={() => void load()} />
        </div>
      ) : null}
      <div className={styles.writeLayout}>
        <div className={styles.writeHead}>
          <div className={styles.writeHeadLeft}>
            <h1 className={styles.writeTitle}>{projectTitle || '方案正文'}</h1>
            <div className={styles.toolbar}>
              <Dropdown
                menu={{
                  items: [
                    {
                      key: 'expand',
                      label: '展示全部',
                      onClick: () =>
                        setExpandedKeys(flattenOutlineNodes(tree).map((n) => n.id)),
                    },
                    {
                      key: 'collapse',
                      label: '折叠全部',
                      onClick: () => setExpandedKeys([]),
                    },
                    {
                      key: 'l2',
                      label: '展示二级',
                      onClick: () => setExpandedKeys(keysToShowLevel(2)),
                    },
                    {
                      key: 'l3',
                      label: '展示三级',
                      onClick: () => setExpandedKeys(keysToShowLevel(3)),
                    },
                  ],
                }}
              >
                <Button size="small" icon={<UnorderedListOutlined />}>
                  层级操作
                </Button>
              </Dropdown>
              <Button size="small" icon={<CopyOutlined />} onClick={() => void onCopyOutline()}>
                复制目录
              </Button>
              <WritingDownloadMenu
                projectId={id}
                chapterId={drawerChapter?.id}
                kind="chapter"
              />
              <Button
                size="small"
                icon={<DeleteOutlined />}
                onClick={() =>
                  modal.confirm({
                    title: '删除目录？',
                    content: '正文步不直接删除目录。请回「生成方案目录」管理树结构。',
                    okText: '去目录',
                    onOk: () => navigate(`/bids/${id}/outline`),
                  })
                }
              >
                删除目录
              </Button>
              <Button size="small" icon={<PictureOutlined />} onClick={onSupplementImages}>
                补充插图
              </Button>
              <WriteQcPanel
                projectId={id}
                currentChapterId={drawerChapter?.id}
                onOpenChapter={(chapterId) => {
                  for (const [nodeId, ch] of chapterByNode) {
                    if (ch.id === chapterId) {
                      openLeaf(nodeId);
                      return;
                    }
                  }
                }}
              />
              <WriteTerminologyPanel projectId={id} currentChapterId={drawerChapter?.id} />
            </div>
          </div>
          <WriteStatsBar stats={stats} />
        </div>

        <div className={`${styles.workspace}${drawerNodeId ? ` ${styles.isSplit}` : ''}`}>
          <div className={styles.treePanel}>
            <div className={styles.treeWrap}>
              <WriteBodyTree
                tree={tree}
                chapterByNode={chapterByNode}
                expandedKeys={expandedKeys}
                onExpand={(keys) => setExpandedKeys(keys as Key[])}
                activeNodeId={drawerNodeId}
                handlers={{
                  onOpenLeaf: openLeaf,
                  onOpenSettings: (nodeId) => {
                    setSettingsMode('edit');
                    setSettingsNodeId(nodeId);
                  },
                  onGenerateLeaf: (nodeId) => void generateLeaf(nodeId),
                  onBatchBranch: startBatchBranch,
                  onAddSibling,
                  onAddChild,
                  onMoveUp: (nodeId) => onMoveSibling(nodeId, 'up'),
                  onMoveDown: (nodeId) => onMoveSibling(nodeId, 'down'),
                  onDeleteNode,
                  writing: writing || stopping || knowledgePolicyBusy || settingsSaving,
                }}
              />
            </div>
          </div>
          <WriteChapterDrawer
            open={Boolean(drawerNodeId)}
            projectId={id}
            chapter={drawerChapter}
            scoreItems={drawerScores}
            knowledgeIds={knowledgeIds}
            knowledgeOptions={knowledgeOptions}
            // 仅当前段 generating 时标「生成中」；批写中已完成段应可立即查看正文
            writing={drawerChapter?.status === 'generating' || stopping}
            onClose={() => setDrawerNodeId(null)}
            onSaved={(updated) => {
              setChapters((prev) => prev.map((c) => (c.id === updated.id ? updated : c)));
            }}
            onRewrite={rewriteDrawer}
            onKnowledgeChange={setKnowledgeIds}
            onKnowledgeBusyChange={setKnowledgePolicyBusy}
            openImagesToken={openImagesToken}
          />
        </div>
      </div>

      <WriteParagraphSettingsModal
        open={Boolean(settingsNode)}
        projectId={id}
        node={settingsNode}
        isLeaf={settingsIsLeaf}
        initialMeta={settingsInitialMeta}
        knowledgeOptions={knowledgeOptions}
        confirmLoading={settingsSaving || (settingsMode === 'rewrite' && writing)}
        modalTitle={
          settingsMode === 'rewrite'
            ? isChapterDone(settingsNodeId ? chapterByNode.get(settingsNodeId) : undefined)
              ? '重编本段'
              : '生成本段'
            : '设置'
        }
        okText={
          settingsMode === 'rewrite'
            ? isChapterDone(settingsNodeId ? chapterByNode.get(settingsNodeId) : undefined)
              ? '重编本段'
              : '生成本段'
            : '保存'
        }
        onCancel={() => {
          setSettingsNodeId(null);
          setSettingsMode('edit');
        }}
        onSave={(payload) => void onSaveSettings(payload)}
      />
    </WritingShell>
  );
}
