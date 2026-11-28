import {
  CopyOutlined,
  DeleteOutlined,
  DownOutlined,
  EditOutlined,
  HolderOutlined,
  ReloadOutlined,
  RightOutlined,
  StarOutlined,
  SubnodeOutlined,
  UnorderedListOutlined,
} from '@ant-design/icons';
import { Alert, App, Button, Collapse, Dropdown, Input, Space, Spin, Splitter, Table, Tooltip, Tree } from 'antd';
import type { DataNode, TreeProps } from 'antd/es/tree';
import { DirectionEditModal } from '../../components/DirectionEditModal';
import { DirectionsBatchEditModal } from '../../components/DirectionsBatchEditModal';
import { WritingDownloadMenu } from '../../components/WritingDownloadMenu';
import {
  LengthPresetModal,
  DEFAULT_SEGMENT_WORDS,
  PAGE_WORDS,
  type LengthPresetValue,
  type WordLengthMode,
} from '../../components/LengthPresetModal';
import {
  OutlineAiEditModal,
  type OutlineAiEditMode,
} from '../../components/OutlineAiEditModal';
import { useCallback, useEffect, useMemo, useRef, useState, type Key, type ReactNode } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { useUnsavedGuard } from '../../hooks/useUnsavedGuard';
import {
  ApiError,
  cancelJob,
  confirmOutline,
  fetchProject,
  flattenOutlineNodes,
  generateOutline,
  generateOutlinePipeline,
  getOutline,
  getParseResult,
  getPlan,
  listAiProviders,
  listOutlineDirections,
  saveOutline,
  type BoqItem,
  type OutlineAiPreviewNode,
  type OutlineDirectionPublic,
  type OutlineNodePublic,
  type OutlineTreePublic,
  type ProviderPublic,
} from '../../api/client';
import { WritingFooterBar, WritingShell, type WritingStep } from '../../layouts/WritingShell';
import { ModelSelect } from '../../components/ModelSelect';
import { confirmProjectRollback } from './confirmProjectRollback';
import { JobProgressHint } from './JobProgressHint';
import { clearJob, rememberJob } from './jobSession';
import { resolveReachedWritingStep } from './resolveReachedWritingStep';
import {
  attachOutlineJob,
  OUTLINE_JOB_WATCH_MS,
  resolveOutlineActiveJob,
  type OutlineGenPhase,
} from './outlineJobAttach';
import {
  directionSummary,
  readOutlineRunSnapshot,
  type OutlineDraftNode,
} from './outlineRunSnapshot';
import {
  addChildNode,
  appendChildren,
  assignIdsToPreview,
  collectAncestorKeys,
  countLeaves,
  findOutlineNode,
  formatOutlineText,
  insertSiblingsAfter,
  moveOutlineNode,
  nodeHasDescendants,
  removeNode,
  replaceChildren,
  replaceNodeSubtree,
  type OutlineDropPosition,
} from '../../utils/outlineTreeOps';
import { coerceScoreItems, type ScoreItem } from '../../utils/scoreItems';
import { schemeCoverageWarnText } from '../../utils/scoreCoverage';

type GenPhase = OutlineGenPhase;

function toTreeData(nodes: OutlineNodePublic[]): DataNode[] {
  return nodes.map((n) => ({
    key: n.id,
    title: n.title,
    children: n.children?.length ? toTreeData(n.children) : undefined,
  }));
}

function updateTitleInTree(nodes: OutlineNodePublic[], id: string, title: string): OutlineNodePublic[] {
  return nodes.map((n) => {
    if (n.id === id) return { ...n, title };
    if (n.children?.length) {
      return { ...n, children: updateTitleInTree(n.children, id, title) };
    }
    return n;
  });
}

type MapTreeEditableOpts = {
  nodes: DataNode[];
  editId: string | null;
  editTitle: string;
  plainTitle: (key: string) => string;
  setEditId: (id: string | null) => void;
  setEditTitle: (t: string) => void;
  onCommit: (id: string, title: string) => void;
  onOpenExpand: (id: string, mode: 'add_child' | 'add_sibling') => void;
  onQuickAddChild: (id: string) => void;
  onOpenOptimize: (id: string) => void;
  onOpenDiff: (id: string) => void;
  onRemove: (id: string) => void;
  nodeLevel: (id: string) => number;
  actionsDisabled: boolean;
};

function mapTreeEditable(opts: MapTreeEditableOpts): DataNode[] {
  const {
    nodes,
    editId,
    editTitle,
    plainTitle,
    setEditId,
    setEditTitle,
    onCommit,
    onOpenExpand,
    onQuickAddChild,
    onOpenOptimize,
    onOpenDiff,
    onRemove,
    nodeLevel,
    actionsDisabled,
  } = opts;
  return nodes.map((node) => {
    const key = String(node.key);
    const level = nodeLevel(key);
    const canAddChild = level < 6;
    const titleCell =
      editId === node.key ? (
        <Input
          size="small"
          value={editTitle}
          autoFocus
          onChange={(e) => setEditTitle(e.target.value)}
          onBlur={() => {
            const fallback = plainTitle(key);
            if (editId) onCommit(editId, editTitle.trim() || fallback);
            setEditId(null);
          }}
          onPressEnter={() => {
            const fallback = plainTitle(key);
            if (editId) onCommit(editId, editTitle.trim() || fallback);
            setEditId(null);
          }}
        />
      ) : (
        <span
          className="outline-row-title"
          role="button"
          tabIndex={0}
          onDoubleClick={() => {
            setEditId(key);
            setEditTitle(plainTitle(key));
          }}
        >
          {node.title as ReactNode}
        </span>
      );

    return {
      ...node,
      title: (
        <span className="outline-row">
          {titleCell}
          {editId === node.key ? null : (
            <span className="outline-row-actions">
              <Dropdown
                disabled={actionsDisabled}
                menu={{
                  items: [
                    {
                      key: 'sibling',
                      label: '增加同级节点',
                      onClick: () => onOpenExpand(key, 'add_sibling'),
                    },
                    {
                      key: 'child',
                      label: '增加子节点',
                      disabled: !canAddChild,
                      onClick: () => onOpenExpand(key, 'add_child'),
                    },
                    { type: 'divider' },
                    {
                      key: 'blank',
                      label: '快速添加空白子节点',
                      disabled: !canAddChild,
                      onClick: () => onQuickAddChild(key),
                    },
                  ],
                }}
              >
                <Tooltip title="增加节点">
                  <Button
                    size="small"
                    className="outline-row-action-btn outline-row-action-btn--labeled"
                    icon={<SubnodeOutlined />}
                    disabled={actionsDisabled}
                    onClick={(e) => e.stopPropagation()}
                  >
                    <span className="outline-row-action-label">增加节点</span>
                  </Button>
                </Tooltip>
              </Dropdown>
              <Tooltip title="目录优化">
                <Button
                  size="small"
                  className="outline-row-action-btn outline-row-action-btn--labeled"
                  icon={<UnorderedListOutlined />}
                  disabled={actionsDisabled}
                  onClick={(e) => {
                    e.stopPropagation();
                    onOpenOptimize(key);
                  }}
                >
                  <span className="outline-row-action-label">目录优化</span>
                </Button>
              </Tooltip>
              <Tooltip title="差异化">
                <Button
                  size="small"
                  className="outline-row-action-btn outline-row-action-btn--labeled"
                  icon={<StarOutlined />}
                  disabled={actionsDisabled}
                  onClick={(e) => {
                    e.stopPropagation();
                    onOpenDiff(key);
                  }}
                >
                  <span className="outline-row-action-label">差异化</span>
                </Button>
              </Tooltip>
              <Tooltip title="删除">
                <Button
                  size="small"
                  className="outline-row-action-btn outline-row-action-btn--icon"
                  danger
                  icon={<DeleteOutlined />}
                  disabled={actionsDisabled}
                  onClick={(e) => {
                    e.stopPropagation();
                    onRemove(key);
                  }}
                />
              </Tooltip>
              <span
                className={`outline-drag-handle${actionsDisabled ? ' is-disabled' : ''}`}
                title={actionsDisabled ? '生成中不可拖拽' : '拖拽排序'}
                aria-label="拖拽排序"
                onClick={(e) => e.stopPropagation()}
                onMouseDown={(e) => e.stopPropagation()}
              >
                <HolderOutlined />
              </span>
            </span>
          )}
        </span>
      ),
      children: node.children
        ? mapTreeEditable({ ...opts, nodes: node.children })
        : undefined,
    };
  });
}

/**
 * Step3：左「目录编写方向」→ 右「预览目录」两段式生成（对齐小晓 IA；Job+轮询）。
 */
export function WritingOutlinePage() {
  const { id = '' } = useParams();
  const navigate = useNavigate();
  const { message, modal } = App.useApp();
  const [tree, setTree] = useState<OutlineNodePublic[]>([]);
  /** 服务端已落盘目录树的序列化基线：tree 与其不同即为未保存修改 */
  const [savedTreeSig, setSavedTreeSig] = useState('[]');
  const treeSig = useMemo(() => JSON.stringify(tree), [tree]);
  const [outlineRevision, setOutlineRevision] = useState(1);
  const [directions, setDirections] = useState<OutlineDirectionPublic[]>([]);
  /** 生成中未发布预览（来自 Job.result 累计快照） */
  const [previewDirections, setPreviewDirections] = useState<OutlineDirectionPublic[]>([]);
  const [previewTree, setPreviewTree] = useState<OutlineNodePublic[]>([]);
  const previewSeqRef = useRef(0);
  const [coverageHint, setCoverageHint] = useState<string | null>(null);
  const [schemeCoverage, setSchemeCoverage] = useState<number | null>(null);
  const [unmappedScoreIds, setUnmappedScoreIds] = useState<string[] | null>(null);
  const [previewUnpublished, setPreviewUnpublished] = useState(false);
  const [projectTitle, setProjectTitle] = useState('');
  const [reachedStep, setReachedStep] = useState<WritingStep>('outline');
  const [loading, setLoading] = useState(true);
  const [genPhase, setGenPhase] = useState<GenPhase>('idle');
  const [modelRef, setModelRef] = useState<string | undefined>();
  const [providers, setProviders] = useState<ProviderPublic[]>([]);
  const [saving, setSaving] = useState(false);
  const [empty, setEmpty] = useState(true);

  useEffect(() => {
    void listAiProviders()
      .then(setProviders)
      .catch(() => setProviders([]));
  }, []);
  const [editId, setEditId] = useState<string | null>(null);
  const [editTitle, setEditTitle] = useState('');
  const [editDir, setEditDir] = useState<OutlineDirectionPublic | null>(null);
  const [batchEditOpen, setBatchEditOpen] = useState(false);
  const [aiEditOpen, setAiEditOpen] = useState(false);
  const [aiEditMode, setAiEditMode] = useState<OutlineAiEditMode>('add_child');
  const [aiEditNodeId, setAiEditNodeId] = useState<string | null>(null);
  const [lengthOpen, setLengthOpen] = useState(false);
  const [wordLengthMode, setWordLengthMode] = useState<WordLengthMode>('smart');
  const [segmentWords, setSegmentWords] = useState(DEFAULT_SEGMENT_WORDS);
  /** 左栏 Collapse：默认展开编写方向（对齐小晓） */
  const [ctxActiveKeys, setCtxActiveKeys] = useState<string[]>(['directions']);
  /** 前序阶段上下文：评分 / 概况 / 清单（只读） */
  const [scoreItems, setScoreItems] = useState<ScoreItem[]>([]);
  const [overview, setOverview] = useState('');
  const [boqItems, setBoqItems] = useState<BoqItem[]>([]);
  const [boqText, setBoqText] = useState('');
  /** 预览树展开键（层级操作） */
  const [expandedKeys, setExpandedKeys] = useState<Key[]>([]);
  const activeJobIdRef = useRef<string | null>(null);
  const recoveringRef = useRef(false);
  /** 防双击/StrictMode 连投两个 Job */
  const generateInFlightRef = useRef(false);
  /** 用户已点取消：冻结预览增量，避免「取消后仍在刷字」的错觉 */
  const cancelRequestedRef = useRef(false);
  const [cancelPending, setCancelPending] = useState(false);

  const generating = genPhase !== 'idle' && genPhase !== 'reconnecting';
  const watching = genPhase !== 'idle';
  useUnsavedGuard(!loading && !generating && treeSig !== savedTreeSig, {
    message: '目录有未保存的修改，离开后将丢失。',
  });
  const displayDirections =
    (watching || previewUnpublished) && previewDirections.length > 0
      ? previewDirections
      : directions;
  // 生成中（方向/目录）不回落正式树，避免「已完成又在生成」错觉
  const displayTree =
    watching && (genPhase === 'directions' || genPhase === 'tree')
      ? previewTree
      : (watching || previewUnpublished) && previewTree.length > 0
        ? previewTree
        : tree;

  const schemeWarnBanner = useMemo(
    () => schemeCoverageWarnText(schemeCoverage, unmappedScoreIds, scoreItems),
    [schemeCoverage, unmappedScoreIds, scoreItems],
  );
  const coverageBanner = schemeWarnBanner || coverageHint;

  const applyRunSnapshot = useCallback((result: unknown) => {
    if (cancelRequestedRef.current) return;
    const snap = readOutlineRunSnapshot(result, { minSeq: previewSeqRef.current });
    if (snap.seq > 0 && snap.seq < previewSeqRef.current) return;
    if (snap.seq > previewSeqRef.current) {
      previewSeqRef.current = snap.seq;
    }
    if (snap.stage) setGenPhase(snap.stage);
    if (snap.directions.length) {
      setPreviewDirections(
        snap.directions.map((d) => ({
          id: d.id,
          sort: d.sort,
          title: d.title,
          content_md: d.content_md,
          catalog_style: null,
          catalog_level: null,
          extra_require: null,
          preview_json: null,
        })),
      );
      setPreviewUnpublished(true);
    }
    if (snap.nodes.length) {
      const toPublic = (n: OutlineDraftNode): OutlineNodePublic => ({
        id: n.id,
        parent_id: n.parent_id,
        title: n.title,
        level: n.level,
        target_words: 0,
        sort: n.sort,
        score_refs: n.score_refs ?? null,
        children: (n.children || []).map(toPublic),
      });
      setPreviewTree(snap.nodes.map(toPublic));
      setPreviewUnpublished(true);
    }
    if (typeof snap.scheme_coverage === 'number') {
      setSchemeCoverage(snap.scheme_coverage);
      setUnmappedScoreIds(snap.unmapped_score_ids ?? null);
    }
    if (snap.coverage_hint) setCoverageHint(snap.coverage_hint);
    else if (typeof snap.leaf_inherited_coverage === 'number' && snap.leaf_inherited_coverage < 0.7) {
      setCoverageHint(
        `叶节点有效评分覆盖约 ${Math.round(snap.leaf_inherited_coverage * 100)}%，请人工核对`,
      );
    }
  }, []);

  const openDirectionEditor = (d: OutlineDirectionPublic) => {
    setEditDir(d);
  };

  const onDirectionApplied = (updated: OutlineDirectionPublic, outline?: OutlineTreePublic) => {
    setDirections((prev) => prev.map((d) => (d.id === updated.id ? updated : d)));
    if (outline) {
      setTree(outline.nodes);
      setSavedTreeSig(JSON.stringify(outline.nodes));
      setOutlineRevision(outline.revision ?? 1);
      setEmpty(outline.nodes.length === 0);
    }
    setEditDir(null);
    message.success('已更新编写方向');
  };

  const loadDirections = useCallback(async () => {
    if (!id) return;
    try {
      const data = await listOutlineDirections(id);
      setDirections(data.items);
    } catch (err) {
      if (!(err instanceof ApiError && err.status === 404)) {
        const msg = err instanceof ApiError ? err.message : '编写方向加载失败';
        message.warning(msg);
      }
      setDirections([]);
    }
  }, [id]);

  const loadOutline = useCallback(async () => {
    if (!id) return;
    setLoading(true);
    try {
      const data = await getOutline(id);
      setTree(data.nodes);
      setSavedTreeSig(JSON.stringify(data.nodes));
      setOutlineRevision(data.revision ?? 1);
      setEmpty(data.nodes.length === 0);
    } catch (err) {
      setTree([]);
      setSavedTreeSig('[]');
      if (err instanceof ApiError && err.status === 404) {
        setEmpty(true);
      } else {
        const msg = err instanceof ApiError ? err.message : '加载失败';
        message.error(msg);
      }
    } finally {
      setLoading(false);
    }
  }, [id]);

  const loadParseContext = useCallback(async () => {
    if (!id) return;
    try {
      const parse = await getParseResult(id);
      const ov = parse.overview;
      let summary = '';
      if (ov && typeof ov === 'object' && !Array.isArray(ov)) {
        const s = (ov as Record<string, unknown>).summary;
        summary = typeof s === 'string' ? s : '';
      }
      setOverview(summary);
      setScoreItems(coerceScoreItems(parse.scores));
      setBoqItems(Array.isArray(parse.boq_items) ? (parse.boq_items as BoqItem[]) : []);
      setBoqText(typeof parse.boq === 'string' ? parse.boq : '');
    } catch {
      setOverview('');
      setScoreItems([]);
      setBoqItems([]);
      setBoqText('');
    }
  }, [id]);

  const onBatchDirectionsChanged = (items: OutlineDirectionPublic[]) => {
    setDirections(items);
  };

  const onBatchDirectionsSaved = (
    items: OutlineDirectionPublic[],
    regeneratedOutline?: boolean,
  ) => {
    setDirections(items);
    setBatchEditOpen(false);
    if (regeneratedOutline) {
      void loadOutline();
    }
  };


  useEffect(() => {
    setTree([]);
    setSavedTreeSig('[]');
    setDirections([]);
    setEmpty(true);
    void (async () => {
      await Promise.all([loadOutline(), loadDirections(), loadParseContext()]);
      if (!id) return;
      try {
        const p = await fetchProject(id);
        setProjectTitle(p.title || '');
        setReachedStep(resolveReachedWritingStep(p.current_step));
      } catch {
        /* 标题可选 */
      }
      try {
        const plan = await getPlan(id);
        if (plan.word_length_mode === 'fixed' || plan.word_length_mode === 'smart') {
          setWordLengthMode(plan.word_length_mode);
        }
        if (typeof plan.segment_word_count === 'number' && plan.segment_word_count > 0) {
          setSegmentWords(plan.segment_word_count);
        }
      } catch {
        /* 规划可能尚未创建 */
      }
      // 刷新恢复：session 或服务端活跃 Job
      if (recoveringRef.current) return;
      const active = await resolveOutlineActiveJob(id);
      if (!active) return;
      recoveringRef.current = true;
      setGenPhase(active.phase);
      activeJobIdRef.current = active.job.id;
      applyRunSnapshot(active.job.result);
      let keepWatch = false;
      try {
        const job = await attachOutlineJob({
          projectId: id,
          jobId: active.job.id,
          timeoutMs: OUTLINE_JOB_WATCH_MS,
          onUpdate: (j) => {
            applyRunSnapshot(j.result);
          },
          onReconnect: () => setGenPhase('reconnecting'),
        });
        if (job.status === 'cancelled') {
          message.info('已取消生成');
          setPreviewUnpublished(true);
        } else if (job.status !== 'succeeded') {
          message.error(job.error || '任务失败');
          setPreviewUnpublished(true);
        } else if (active.job.type === 'gen_outline_pipeline') {
          await loadDirections();
          await loadOutline();
          setPreviewUnpublished(false);
          setPreviewDirections([]);
          setPreviewTree([]);
          const cov = readOutlineRunSnapshot(job.result);
          if (typeof cov.scheme_coverage === 'number') {
            setSchemeCoverage(cov.scheme_coverage);
            setUnmappedScoreIds(cov.unmapped_score_ids ?? null);
          }
          const schemeWarn = schemeCoverageWarnText(
            cov.scheme_coverage,
            cov.unmapped_score_ids,
            scoreItems,
          );
          if (schemeWarn || cov.coverage_hint) {
            const hint = schemeWarn || cov.coverage_hint!;
            setCoverageHint(hint);
            message.warning(hint);
          } else if (
            typeof cov.leaf_inherited_coverage === 'number' &&
            cov.leaf_inherited_coverage < 0.7
          ) {
            const hint = `目录已生成；叶节点有效评分覆盖约 ${Math.round(cov.leaf_inherited_coverage * 100)}%，请人工核对`;
            setCoverageHint(hint);
            message.warning(hint);
          } else {
            setCoverageHint(null);
            setSchemeCoverage(null);
            setUnmappedScoreIds(null);
            message.success('目录已生成');
          }
        } else if (active.phase === 'directions') {
          await loadDirections();
          message.success('编写方向已生成');
        } else if (active.phase === 'tree') {
          await loadOutline();
          setPreviewUnpublished(false);
          setPreviewTree([]);
          message.success('目录已生成');
        } else if (active.phase === 'alloc') {
          message.success('篇幅已分配');
          navigate(`/bids/${id}/write`);
        }
      } catch (err) {
        keepWatch = true;
        setGenPhase('reconnecting');
        setPreviewUnpublished(true);
        message.warning(err instanceof ApiError ? err.message : '连接中断，可刷新继续跟踪后台任务');
      } finally {
        recoveringRef.current = false;
        if (!keepWatch) {
          activeJobIdRef.current = null;
          setGenPhase('idle');
          // 成功路径已 load；此处仅兜底刷新，不再先清预览
          await Promise.all([loadOutline(), loadDirections()]);
        }
      }
    })();
  }, [id, loadOutline, loadDirections, loadParseContext, navigate]);

  const plainTitleById = useMemo(() => {
    const m = new Map<string, string>();
    for (const n of flattenOutlineNodes(displayTree)) m.set(n.id, n.title);
    return m;
  }, [displayTree]);

  const levelById = useMemo(() => {
    const m = new Map<string, number>();
    for (const n of flattenOutlineNodes(displayTree)) m.set(n.id, n.level);
    return m;
  }, [displayTree]);

  const onAddChild = useCallback((parentId: string) => {
    setTree((prev) => addChildNode(prev, parentId));
    setEmpty(false);
    setExpandedKeys((prev) => (prev.includes(parentId) ? prev : [...prev, parentId]));
  }, []);

  const openAiEdit = useCallback((mode: OutlineAiEditMode, nodeId: string | null) => {
    setAiEditMode(mode);
    setAiEditNodeId(nodeId);
    setAiEditOpen(true);
  }, []);

  const aiSourceNode = useMemo(() => {
    if (!aiEditNodeId) return null;
    return findOutlineNode(tree, aiEditNodeId);
  }, [tree, aiEditNodeId]);

  const onAiApply = useCallback(
    (preview: OutlineAiPreviewNode[], mode: OutlineAiEditMode, nodeId: string | null) => {
      if (mode === 'diff' && !nodeId) {
        const next = assignIdsToPreview(preview, null, 1);
        setTree(next);
        setEmpty(next.length === 0);
        setExpandedKeys(next.map((n) => n.id));
        setAiEditOpen(false);
        message.success('已应用一键差异化（请保存）');
        return;
      }
      if (!nodeId) {
        message.error('缺少目标节点');
        return;
      }
      const anchor = findOutlineNode(tree, nodeId);
      if (!anchor && mode !== 'diff') {
        message.error('目标节点不存在');
        return;
      }

      if (mode === 'add_child') {
        const kids = assignIdsToPreview(preview, nodeId, Math.min(6, (anchor?.level ?? 1) + 1));
        setTree((prev) => appendChildren(prev, nodeId, kids));
        setExpandedKeys((prev) => {
          const trail = collectAncestorKeys(tree, nodeId) ?? [nodeId];
          const set = new Set([...prev.map(String), ...trail]);
          return Array.from(set);
        });
      } else if (mode === 'add_sibling') {
        const siblings = assignIdsToPreview(preview, anchor?.parent_id ?? null, anchor?.level ?? 1);
        setTree((prev) => insertSiblingsAfter(prev, nodeId, siblings));
      } else if (mode === 'optimize') {
        const [nextRoot] = assignIdsToPreview(preview, anchor?.parent_id ?? null, anchor?.level ?? 1);
        if (!nextRoot) {
          message.error('预览无效');
          return;
        }
        setTree((prev) => replaceNodeSubtree(prev, nodeId, nextRoot));
        setExpandedKeys((prev) => {
          const trail = collectAncestorKeys(tree, nodeId) ?? [nodeId];
          const set = new Set([...prev.map(String), ...trail]);
          return Array.from(set);
        });
      } else {
        // 节点差异化：替换子节点
        const kids = assignIdsToPreview(preview, nodeId, Math.min(6, (anchor?.level ?? 1) + 1));
        setTree((prev) => replaceChildren(prev, nodeId, kids));
        setExpandedKeys((prev) => {
          const trail = collectAncestorKeys(tree, nodeId) ?? [nodeId];
          const set = new Set([...prev.map(String), ...trail, nodeId]);
          return Array.from(set);
        });
      }
      setEmpty(false);
      setAiEditOpen(false);
      message.success('已应用到本地目录（请保存）');
    },
    [tree],
  );

  const treeWrapRef = useRef<HTMLDivElement | null>(null);
  const [treeDragging, setTreeDragging] = useState(false);
  /** dragstart 的 target 是整行 treenode，需用 mousedown 记录是否从手柄发起 */
  const dragFromHandleRef = useRef(false);

  // 对齐小晓：仅允许从手柄发起拖拽（捕获阶段拦截，避免 rc-tree 整行 dragging）
  useEffect(() => {
    const wrap = treeWrapRef.current;
    if (!wrap) return;

    const onMouseDownCapture = (e: MouseEvent) => {
      const target = e.target as HTMLElement | null;
      const handle = target?.closest?.('.outline-drag-handle') as HTMLElement | null;
      dragFromHandleRef.current = Boolean(
        handle && !handle.classList.contains('is-disabled') && !generating,
      );
    };

    const clearAllow = () => {
      dragFromHandleRef.current = false;
    };

    const onDragStartCapture = (e: DragEvent) => {
      if (!dragFromHandleRef.current) {
        e.preventDefault();
        e.stopPropagation();
      }
      dragFromHandleRef.current = false;
    };

    wrap.addEventListener('mousedown', onMouseDownCapture, true);
    wrap.addEventListener('mouseup', clearAllow, true);
    wrap.addEventListener('dragend', clearAllow, true);
    wrap.addEventListener('dragstart', onDragStartCapture, true);
    return () => {
      wrap.removeEventListener('mousedown', onMouseDownCapture, true);
      wrap.removeEventListener('mouseup', clearAllow, true);
      wrap.removeEventListener('dragend', clearAllow, true);
      wrap.removeEventListener('dragstart', onDragStartCapture, true);
    };
  }, [generating]);

  const onTreeDragStart = useCallback<NonNullable<TreeProps['onDragStart']>>(
    ({ event, node }) => {
      setTreeDragging(true);
      try {
        event.dataTransfer.effectAllowed = 'move';
      } catch {
        /* ignore */
      }
      const title = plainTitleById.get(String(node.key)) || '目录节点';
      const ghost = document.createElement('div');
      ghost.className = 'outline-tree-drag-preview';
      ghost.textContent = title;
      document.body.appendChild(ghost);
      try {
        event.dataTransfer.setDragImage(ghost, 16, 14);
      } catch {
        /* 部分环境不支持自定义拖影 */
      }
      window.setTimeout(() => ghost.remove(), 0);
    },
    [plainTitleById],
  );

  const onTreeDragEnd = useCallback<NonNullable<TreeProps['onDragEnd']>>(() => {
    setTreeDragging(false);
  }, []);

  const onTreeDrop = useCallback<NonNullable<TreeProps['onDrop']>>(
    (info) => {
      setTreeDragging(false);
      if (generating) return;
      const dragId = String(info.dragNode.key);
      const dropId = String(info.node.key);
      const dropPos = info.node.pos.split('-');
      const dropOffset = info.dropPosition - Number(dropPos[dropPos.length - 1]);
      let position: OutlineDropPosition;
      if (!info.dropToGap) {
        position = 'inside';
      } else if (dropOffset === -1) {
        position = 'before';
      } else {
        position = 'after';
      }
      setTree((prev) => {
        const next = moveOutlineNode(prev, dragId, dropId, position);
        if (next === prev && dragId !== dropId) {
          message.warning('无法移动到该位置');
        }
        return next;
      });
    },
    [generating],
  );

  const onRemoveNode = useCallback((nodeId: string) => {
    const runRemove = () => {
      setTree((prev) => {
        const next = removeNode(prev, nodeId);
        setEmpty(next.length === 0);
        return next;
      });
    };
    if (nodeHasDescendants(tree, nodeId)) {
      modal.confirm({
        title: '删除节点',
        content: '将同时删除其下所有子节点，是否继续？',
        okText: '删除',
        okButtonProps: { danger: true },
        cancelText: '取消',
        onOk: runRemove,
      });
    } else {
      runRemove();
    }
  }, [tree]);

  const onCopyOutline = useCallback(async () => {
    if (displayTree.length === 0) {
      message.warning('暂无目录可复制');
      return;
    }
    try {
      // 与右栏所见一致：预览未发布时复制 preview，否则复制正式树
      await navigator.clipboard.writeText(formatOutlineText(displayTree));
      message.success('已复制到剪贴板');
    } catch {
      message.error('复制失败');
    }
  }, [displayTree]);

  const onClearOutline = useCallback(() => {
    modal.confirm({
      title: '删除目录',
      content: '将清空当前预览目录（若已有正式树，需再点保存才会写入服务端）',
      okText: '删除',
      okButtonProps: { danger: true },
      cancelText: '取消',
      onOk: () => {
        setTree([]);
        setPreviewTree([]);
        setPreviewUnpublished(false);
        setEmpty(true);
        setExpandedKeys([]);
      },
    });
  }, [modal]);

  const treeData = useMemo(() => {
    const source =
      watching && (genPhase === 'directions' || genPhase === 'tree')
        ? previewTree
        : (watching || previewUnpublished) && previewTree.length > 0
          ? previewTree
          : tree;
    const base = toTreeData(source);
    const plainTitle = (key: string) => plainTitleById.get(key) ?? '';
    return mapTreeEditable({
      nodes: base,
      editId,
      editTitle,
      plainTitle,
      setEditId,
      setEditTitle,
      onCommit: (nodeId, title) => setTree((prev) => updateTitleInTree(prev, nodeId, title)),
      onOpenExpand: (nid, mode) => openAiEdit(mode, nid),
      onQuickAddChild: onAddChild,
      onOpenOptimize: (nid) => openAiEdit('optimize', nid),
      onOpenDiff: (nid) => openAiEdit('diff', nid),
      onRemove: onRemoveNode,
      nodeLevel: (id) => levelById.get(id) ?? 1,
      actionsDisabled: generating,
    });
  }, [
    tree,
    previewTree,
    previewUnpublished,
    watching,
    genPhase,
    editId,
    editTitle,
    plainTitleById,
    levelById,
    onAddChild,
    onRemoveNode,
    openAiEdit,
    generating,
  ]);

  const nodeCount = useMemo(() => flattenOutlineNodes(displayTree).length, [displayTree]);
  const leafCount = useMemo(() => countLeaves(displayTree), [displayTree]);
  const estWords =
    leafCount * (wordLengthMode === 'smart' ? DEFAULT_SEGMENT_WORDS : segmentWords);
  const estPages = leafCount === 0 ? 0 : Math.ceil(estWords / PAGE_WORDS);
  const segmentHint =
    wordLengthMode === 'smart' ? '智能分配' : `单段 ${segmentWords} 字`;

  const allNodeKeys = useMemo(
    () => flattenOutlineNodes(displayTree).map((n) => n.id),
    [displayTree],
  );

  /** 展开 level < maxVisible 的节点，使「展示 N 级」时第 N 级可见 */
  const keysToShowLevel = useCallback(
    (maxVisibleLevel: number) =>
      flattenOutlineNodes(displayTree)
        .filter((n) => n.level < maxVisibleLevel)
        .map((n) => n.id),
    [displayTree],
  );

  useEffect(() => {
    setExpandedKeys(allNodeKeys);
  }, [allNodeKeys]);

  const statusHint =
    genPhase === 'reconnecting'
      ? '连接中断，后台任务可能仍在运行，可刷新继续跟踪…'
      : cancelPending
        ? '正在取消，即将停止输出…'
      : genPhase === 'directions'
      ? '编写方向生成中，请勿离开…'
      : genPhase === 'tree'
        ? '预览目录生成中（编写方向完成后的第二段）…'
        : genPhase === 'alloc'
          ? '智能分配篇幅中…'
          : null;

  const onCancelGenerate = () => {
    const jobId = activeJobIdRef.current;
    if (!jobId) {
      message.info('任务尚未就绪，请稍后再取消');
      return;
    }
    cancelRequestedRef.current = true;
    setCancelPending(true);
    void cancelJob(jobId)
      .then(() => message.success('已停止接收新输出，正在终止任务…'))
      .catch((e) => {
        cancelRequestedRef.current = false;
        setCancelPending(false);
        message.error(e instanceof ApiError ? e.message : '取消失败');
      });
  };

  const onGenerate = async (mode: 'auto' | 'pipeline' | 'tree' = 'auto') => {
    if (!id || watching || generateInFlightRef.current) return;
    generateInFlightRef.current = true;
    // 正式方向表非空 → 仅重生树；否则走方向+树流水线
    const formalDirsExist = displayDirections.length > 0;
    const usePipeline =
      mode === 'pipeline' || (mode === 'auto' && !formalDirsExist);
    cancelRequestedRef.current = false;
    setCancelPending(false);
    setGenPhase(usePipeline ? 'directions' : 'tree');
    if (usePipeline) {
      setPreviewDirections([]);
    }
    setPreviewTree([]);
    setPreviewUnpublished(false);
    previewSeqRef.current = 0;
    setCoverageHint(null);
    let keepWatch = false;
    try {
      const { job_id } = usePipeline
        ? await generateOutlinePipeline(
            id,
            modelRef ? { model_ref: modelRef } : undefined,
          )
        : await generateOutline(
            id,
            modelRef ? { model_ref: modelRef } : undefined,
          );
      activeJobIdRef.current = job_id;
      rememberJob('outline', id, job_id);
      const job = await attachOutlineJob({
        projectId: id,
        jobId: job_id,
        timeoutMs: OUTLINE_JOB_WATCH_MS,
        onUpdate: (j) => {
          applyRunSnapshot(j.result);
        },
        onReconnect: () => setGenPhase('reconnecting'),
      });
      if (job.status === 'cancelled') {
        message.info('已取消生成');
        setPreviewUnpublished(true);
        await loadDirections();
        await loadOutline();
        return;
      }
      if (job.status !== 'succeeded') {
        message.error(job.error || '目录生成失败，可手动编辑后保存');
        setPreviewUnpublished(true);
        await loadDirections();
        await loadOutline();
        return;
      }
      // 先灌入正式表，再撤预览，避免右栏闪空像「又生成一遍」
      await loadDirections();
      await loadOutline();
      setPreviewUnpublished(false);
      setPreviewDirections([]);
      setPreviewTree([]);
      const cov = readOutlineRunSnapshot(job.result);
      if (typeof cov.scheme_coverage === 'number') {
        setSchemeCoverage(cov.scheme_coverage);
        setUnmappedScoreIds(cov.unmapped_score_ids ?? null);
      }
      const schemeWarn = schemeCoverageWarnText(
        cov.scheme_coverage,
        cov.unmapped_score_ids,
        scoreItems,
      );
      if (schemeWarn || cov.coverage_hint) {
        const hint = schemeWarn || cov.coverage_hint!;
        setCoverageHint(hint);
        message.warning(hint);
      } else if (
        typeof cov.leaf_inherited_coverage === 'number' &&
        cov.leaf_inherited_coverage < 0.7 &&
        cov.leaf_inherited_coverage >= 0
      ) {
        const hint = `目录已生成；叶节点有效评分覆盖约 ${Math.round(cov.leaf_inherited_coverage * 100)}%，请人工核对`;
        setCoverageHint(hint);
        message.warning(hint);
      } else {
        setCoverageHint(null);
        setSchemeCoverage(null);
        setUnmappedScoreIds(null);
        message.success(usePipeline ? '目录与编写方向已生成' : '目录已重新生成');
      }
    } catch (err) {
      if (err instanceof ApiError && err.code === 40952) {
        keepWatch = false;
        setGenPhase('idle');
        activeJobIdRef.current = null;
        message.warning(err.message || '目录写入任务进行中，请稍后再试');
        return;
      }
      keepWatch = true;
      setGenPhase('reconnecting');
      setPreviewUnpublished(true);
      message.warning(
        err instanceof ApiError ? err.message : '生成观察中断，可刷新继续跟踪后台任务',
      );
    } finally {
      generateInFlightRef.current = false;
      if (!keepWatch) {
        activeJobIdRef.current = null;
        clearJob('outline', id);
        setGenPhase('idle');
        cancelRequestedRef.current = false;
        setCancelPending(false);
      }
    }
  };

  const onSave = async () => {
    if (!id) return;
    setSaving(true);
    try {
      const nodes = flattenOutlineNodes(tree);
      const saved = await saveOutline(id, { nodes, expected_revision: outlineRevision });
      setOutlineRevision(saved.revision ?? outlineRevision);
      setSavedTreeSig(JSON.stringify(tree));
      message.success('已保存');
      setEmpty(nodes.length === 0);
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '保存失败';
      message.error(msg);
    } finally {
      setSaving(false);
    }
  };

  const canBrowseWrite = reachedStep === 'write';

  const onConfirmNext = async () => {
    if (!id) return;
    // 正文阶段可能已到达；以最新项目进度为准，避免重复弹篇幅配置。
    const project = await fetchProject(id).catch(() => null);
    const latestReached = project
      ? resolveReachedWritingStep(project.current_step)
      : reachedStep;
    if (project) setReachedStep(latestReached);
    if (latestReached === 'write') {
      setLengthOpen(false);
      navigate(`/bids/${id}/write`);
      return;
    }
    if (nodeCount === 0) {
      message.warning('请先生成或编写目录');
      return;
    }
    setLengthOpen(true);
  };

  const onLengthConfirm = async (value: LengthPresetValue) => {
    if (!id) return;
    setSaving(true);
    try {
      const saved = await saveOutline(id, {
        nodes: flattenOutlineNodes(tree),
        expected_revision: outlineRevision,
      });
      setOutlineRevision(saved.revision ?? outlineRevision);
      setSavedTreeSig(JSON.stringify(tree));
      const confirmed = await confirmOutline(id, {
        word_length_mode: value.word_length_mode,
        segment_word_count: value.segment_word_count,
      });
      // 智能分配：等 Job 落叶字数并推进 WRITE 后再进正文
      if (confirmed.job_id) {
        setGenPhase('alloc');
        activeJobIdRef.current = confirmed.job_id;
        rememberJob('outline', id, confirmed.job_id);
        let job;
        try {
          job = await attachOutlineJob({ projectId: id, jobId: confirmed.job_id });
        } finally {
          activeJobIdRef.current = null;
          setGenPhase('idle');
        }
        if (job.status === 'cancelled') {
          message.info('已取消篇幅分配');
          return;
        }
        if (job.status !== 'succeeded') {
          message.error(job.error || '智能分配篇幅失败，请重试');
          return;
        }
        const source = (job.result as { result_source?: string } | null)?.result_source;
        if (source === 'heuristic_fallback') {
          message.warning('智能分配未命中模型，已按评分权重启发式落档');
        }
      }
      setWordLengthMode(value.word_length_mode);
      setSegmentWords(value.segment_word_count);
      setLengthOpen(false);
      navigate(`/bids/${id}/write`);
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '无法进入下一步';
      message.error(msg);
    } finally {
      setSaving(false);
    }
  };

  const hasDirections = displayDirections.length > 0;

  return (
    <WritingShell
      step="outline"
      bidId={id}
      reached={reachedStep}
      footer={
        <WritingFooterBar
          left={
            <Dropdown
              menu={{
                items: [
                  {
                    key: 'plan',
                    label: '生成项目规划',
                    onClick: () => {
                      if (!id) return;
                      confirmProjectRollback({
                        projectId: id,
                        to: 'plan',
                        onDone: () => navigate(`/bids/${id}/plan`),
                        message,
                        modal,
                      });
                    },
                  },
                ],
              }}
            >
              <Button icon={<DownOutlined />} disabled={generating}>
                回退
              </Button>
            </Dropdown>
          }
          center={
            <Space direction="vertical" size={4} style={{ width: '100%' }}>
              {/* 黄灯仅观测提示，不得替换操作区 */}
              {coverageBanner ? (
                <Alert type="warning" showIcon message={coverageBanner} banner />
              ) : null}
              {watching ? (
                <JobProgressHint
                  text={statusHint || '目录生成中…'}
                  onCancel={onCancelGenerate}
                />
              ) : (
                <Space>
                  <ModelSelect
                    providers={providers}
                    value={modelRef}
                    onChange={(v) => setModelRef(v || undefined)}
                    size="small"
                    placeholder="默认模型"
                    style={{ width: 200 }}
                  />
                  {hasDirections ? (
                    <Dropdown.Button
                      icon={<DownOutlined />}
                      onClick={() => void onGenerate('tree')}
                      menu={{
                        items: [
                          {
                            key: 'pipeline',
                            label: '连同编写方向重新生成',
                            onClick: () => void onGenerate('pipeline'),
                          },
                        ],
                      }}
                    >
                      重新生成目录
                    </Dropdown.Button>
                  ) : (
                    <Button
                      icon={<ReloadOutlined />}
                      onClick={() => void onGenerate('pipeline')}
                    >
                      生成目录
                    </Button>
                  )}
                  <Button
                    disabled={empty || generating}
                    onClick={() => openAiEdit('diff', null)}
                  >
                    一键差异化
                  </Button>
                  <Button type="primary" loading={saving} onClick={() => void onConfirmNext()}>
                    {canBrowseWrite ? '查看方案正文' : '下一步：生成方案正文'}
                  </Button>
                  <Button onClick={() => void onSave()} loading={saving} disabled={generating}>
                    保存
                  </Button>
                </Space>
              )}
            </Space>
          }
        />
      }
    >
      <Spin spinning={loading} className="outline-spin" wrapperClassName="outline-spin">
        <div className="outline-layout">
          <Splitter className="outline-splitter">
            <Splitter.Panel defaultSize={370} min={280} max="48%">
              <aside className="wc-side-nav outline-dir-nav">
                <div className="wc-side-title" title={projectTitle}>
                  {projectTitle || '本方案'}
                </div>
                <Collapse
                  className="outline-ctx-collapse"
                  bordered={false}
                  expandIconPosition="end"
                  activeKey={ctxActiveKeys}
                  onChange={(keys) =>
                    setCtxActiveKeys(Array.isArray(keys) ? keys.map(String) : [String(keys)])
                  }
                  items={[
                    {
                      key: 'directions',
                      className: 'outline-ctx-item',
                      label: (
                        <div className="outline-ctx-label">
                          <span>目录编写方向</span>
                          <Button
                            type="link"
                            size="small"
                            className="outline-dir-edit-all"
                            icon={<EditOutlined />}
                            disabled={generating || !hasDirections}
                            onClick={(e) => {
                              e.stopPropagation();
                              if (!hasDirections) return;
                              setCtxActiveKeys((prev) =>
                                prev.includes('directions') ? prev : [...prev, 'directions'],
                              );
                              setBatchEditOpen(true);
                            }}
                          >
                            编辑
                          </Button>
                        </div>
                      ),
                      children: hasDirections ? (
                        <ul className="outline-dir-list">
                          {displayDirections.map((d, idx) => (
                            <li key={d.id} className="outline-dir-item">
                              <button
                                type="button"
                                className="outline-dir-item-main"
                                disabled={generating}
                                title={d.title}
                                onClick={() => openDirectionEditor(d)}
                              >
                                <span className="outline-dir-item-text">
                                  第{idx + 1}章 {d.title}
                                  {generating && genPhase === 'directions' && !d.content_md.trim()
                                    ? '（生成中…）'
                                    : previewUnpublished && d.content_md.trim()
                                      ? '（未发布预览）'
                                      : generating && d.content_md.trim()
                                        ? '（预览）'
                                        : ''}
                                </span>
                                {directionSummary(d.content_md) ? (
                                  <div className="meta outline-dir-summary">
                                    {directionSummary(d.content_md)}
                                  </div>
                                ) : null}
                              </button>
                              <Button
                                size="small"
                                className="outline-dir-modify"
                                icon={<EditOutlined />}
                                disabled={generating}
                                onClick={() => openDirectionEditor(d)}
                              >
                                修改
                              </Button>
                              <RightOutlined
                                className="outline-dir-chevron"
                                onClick={() => !generating && openDirectionEditor(d)}
                              />
                            </li>
                          ))}
                        </ul>
                      ) : (
                        <div className="meta outline-dir-empty">
                          {generating ? '正在准备章节…' : '生成后将在此展示各章编写方向'}
                        </div>
                      ),
                    },
                    {
                      key: 'score',
                      className: 'outline-ctx-item',
                      label: '按技术评分项',
                      children: scoreItems.length ? (
                        <Table
                          size="small"
                          pagination={false}
                          rowKey="id"
                          dataSource={scoreItems}
                          columns={[
                            { title: '名称', dataIndex: 'name', ellipsis: true },
                            { title: '分', dataIndex: 'points', width: 48 },
                          ]}
                        />
                      ) : (
                        <span className="meta">暂无评分项</span>
                      ),
                    },
                    {
                      key: 'overview',
                      className: 'outline-ctx-item',
                      label: '工程概况',
                      children: (
                        <pre className="outline-ctx-pre">{overview.trim() || '暂无概况'}</pre>
                      ),
                    },
                    {
                      key: 'boq',
                      className: 'outline-ctx-item',
                      label: '工程量清单',
                      children: boqItems.length ? (
                        <Table
                          size="small"
                          pagination={{ pageSize: 6, size: 'small' }}
                          rowKey={(_, i) => String(i)}
                          dataSource={boqItems}
                          scroll={{ x: true }}
                          columns={[
                            { title: '名称', dataIndex: 'name', ellipsis: true },
                            { title: '量', dataIndex: 'qty', width: 56 },
                            { title: '限价', dataIndex: 'price', width: 64 },
                          ]}
                        />
                      ) : (
                        <pre className="outline-ctx-pre">{boqText.trim() || '暂无清单'}</pre>
                      ),
                    },
                  ]}
                />
              </aside>
            </Splitter.Panel>
            <Splitter.Panel min={360}>
              <div className="wc-doc-panel outline-preview-panel">
                <div className="outline-preview-toolbar">
                  <div className="outline-preview-toolbar-actions">
                    <strong className="outline-preview-title">预览目录</strong>
                    <Space size={8} className="outline-preview-toolbar-btns">
                      <Dropdown
                        menu={{
                          items: [
                            {
                              key: 'expand-all',
                              label: '展示全部',
                              disabled: displayTree.length === 0,
                              onClick: () => setExpandedKeys(allNodeKeys),
                            },
                            {
                              key: 'collapse-all',
                              label: '折叠全部',
                              disabled: displayTree.length === 0,
                              onClick: () => setExpandedKeys([]),
                            },
                            {
                              key: 'show-l2',
                              label: '展示二级',
                              disabled: displayTree.length === 0,
                              onClick: () => setExpandedKeys(keysToShowLevel(2)),
                            },
                            {
                              key: 'show-l3',
                              label: '展示三级',
                              disabled: displayTree.length === 0,
                              onClick: () => setExpandedKeys(keysToShowLevel(3)),
                            },
                          ],
                        }}
                      >
                        <Button
                          size="small"
                          disabled={generating || displayTree.length === 0}
                        >
                          层级操作 <DownOutlined />
                        </Button>
                      </Dropdown>
                      <Button
                        size="small"
                        icon={<CopyOutlined />}
                        disabled={generating || displayTree.length === 0}
                        onClick={() => void onCopyOutline()}
                      >
                        复制目录
                      </Button>
                      <WritingDownloadMenu
                        projectId={id}
                        disabled={generating || displayTree.length === 0}
                      />
                      <Button
                        size="small"
                        danger
                        icon={<DeleteOutlined />}
                        disabled={generating || displayTree.length === 0}
                        onClick={onClearOutline}
                      >
                        删除目录
                      </Button>
                    </Space>
                  </div>
                  <div className="outline-preview-stats">
                    <div className="outline-stat-row">
                      <span className="outline-stat-item outline-stat-item--left">
                        <span className="outline-stat-label">全部节点</span>
                        <span className="outline-stat-value">{nodeCount}</span>
                        <span className="outline-stat-unit">个</span>
                      </span>
                      <span className="outline-stat-divider" aria-hidden />
                      <span className="outline-stat-item outline-stat-item--right">
                        <span className="outline-stat-label">预估字数</span>
                        <span className="outline-stat-value">{estWords.toLocaleString()}</span>
                        <span className="outline-stat-hint">（{segmentHint}）</span>
                      </span>
                    </div>
                    <div className="outline-stat-row">
                      <span className="outline-stat-item outline-stat-item--left">
                        <span className="outline-stat-label">正文节点</span>
                        <span className="outline-stat-value">{leafCount}</span>
                        <span className="outline-stat-unit">个</span>
                      </span>
                      <span className="outline-stat-divider" aria-hidden />
                      <span className="outline-stat-item outline-stat-item--right">
                        <span className="outline-stat-label">预估页数</span>
                        <span className="outline-stat-value">{estPages}</span>
                        <span className="outline-stat-hint">（每页 {PAGE_WORDS} 字）</span>
                      </span>
                    </div>
                  </div>
                </div>
                <div
                  ref={treeWrapRef}
                  className={`outline-tree-wrap${treeDragging ? ' is-dragging' : ''}`}
                >
                  {displayTree.length > 0 ? (
                    <Tree
                      blockNode
                      selectable={false}
                      draggable={
                        generating
                          ? false
                          : { icon: false, nodeDraggable: () => true }
                      }
                      treeData={treeData}
                      expandedKeys={expandedKeys}
                      onExpand={(keys) => setExpandedKeys(keys)}
                      onDragStart={onTreeDragStart}
                      onDragEnd={onTreeDragEnd}
                      onDrop={onTreeDrop}
                    />
                  ) : (
                    <span className="meta">
                      {genPhase === 'tree'
                        ? '未发布目录预览生成中…'
                        : generating
                          ? '等待目录预览…'
                          : '暂无目录节点'}
                    </span>
                  )}
                </div>
              </div>
            </Splitter.Panel>
          </Splitter>
        </div>
      </Spin>

      <DirectionEditModal
        open={Boolean(editDir)}
        projectId={id}
        direction={editDir}
        onCancel={() => setEditDir(null)}
        onApplied={onDirectionApplied}
      />
      <DirectionsBatchEditModal
        open={batchEditOpen}
        projectId={id ?? ''}
        directions={directions}
        hasOutlineTree={tree.length > 0}
        onCancel={() => setBatchEditOpen(false)}
        onChanged={onBatchDirectionsChanged}
        onSaved={onBatchDirectionsSaved}
      />
      <OutlineAiEditModal
        open={aiEditOpen}
        projectId={id}
        mode={aiEditMode}
        nodeId={aiEditNodeId}
        sourceTree={tree}
        sourceNode={aiSourceNode}
        onCancel={() => setAiEditOpen(false)}
        onApply={onAiApply}
      />
      <LengthPresetModal
        open={lengthOpen && !canBrowseWrite}
        confirmLoading={saving}
        leafCount={leafCount}
        initialMode={wordLengthMode}
        initialSegmentWords={segmentWords}
        onCancel={() => setLengthOpen(false)}
        onOk={(v) => void onLengthConfirm(v)}
      />
    </WritingShell>
  );
}
