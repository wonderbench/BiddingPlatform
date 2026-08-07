import {
  CopyOutlined,
  DeleteOutlined,
  DownOutlined,
  EditOutlined,
  HolderOutlined,
  ReloadOutlined,
  RightOutlined,
  SisternodeOutlined,
  StarOutlined,
  SubnodeOutlined,
} from '@ant-design/icons';
import { Alert, Button, Dropdown, Input, Modal, Space, Spin, Tag, Tooltip, Tree, message } from 'antd';
import { DirectionEditModal } from '../../components/DirectionEditModal';
import { DirectionsBatchEditModal } from '../../components/DirectionsBatchEditModal';
import type { DataNode } from 'antd/es/tree';
import { useCallback, useEffect, useMemo, useState, type Key, type ReactNode } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import {
  ApiError,
  confirmOutline,
  fetchProject,
  flattenOutlineNodes,
  generateOutline,
  generateOutlineDirections,
  getOutline,
  getParseResult,
  listOutlineDirections,
  pollJobUntilDone,
  saveOutline,
  waitJobTerminalViaSse,
  type OutlineDirectionPublic,
  type OutlineNodePublic,
  type OutlineTreePublic,
} from '../../api/client';
import { WritingFooterBar, WritingShell } from '../../layouts/WritingShell';
import {
  computeScoreCoverage,
  nodeScoreTagSummary,
  resolveScoresByRefs,
  shortScoreName,
} from '../../utils/scoreCoverage';
import {
  addChildNode,
  addSiblingAfter,
  countLeaves,
  formatOutlineText,
  nodeHasDescendants,
  removeNode,
} from '../../utils/outlineTreeOps';
import { coerceScoreItems, type ScoreItem } from '../../utils/scoreItems';

type GenPhase = 'idle' | 'directions' | 'tree';

function toTreeData(nodes: OutlineNodePublic[], scoreItems: ScoreItem[]): DataNode[] {
  return nodes.map((n) => {
    const resolved = resolveScoresByRefs(scoreItems, n.score_refs);
    const { tags, extra } = nodeScoreTagSummary(scoreItems, n.score_refs);
    const title =
      resolved.length > 0 ? (
        <span className="outline-node-title">
          <span>{n.title}</span>
          <span className="outline-node-score-tags">
            {resolved.slice(0, tags.length).map((r) => (
              <Tag key={r.id} bordered={false}>
                {shortScoreName(r.name)}
              </Tag>
            ))}
            {extra > 0 ? <Tag bordered={false}>+{extra}</Tag> : null}
          </span>
        </span>
      ) : (
        n.title
      );
    return {
      key: n.id,
      title,
      children: n.children?.length ? toTreeData(n.children, scoreItems) : undefined,
    };
  });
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
  onAddChild: (id: string) => void;
  onAddSibling: (id: string) => void;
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
    onAddChild,
    onAddSibling,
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
              <Tooltip title="增加子节点">
                <Button
                  type="text"
                  size="small"
                  className="outline-row-icon-btn"
                  icon={<SubnodeOutlined />}
                  disabled={actionsDisabled || !canAddChild}
                  onClick={(e) => {
                    e.stopPropagation();
                    onAddChild(key);
                  }}
                />
              </Tooltip>
              <Tooltip title="增加同级">
                <Button
                  type="text"
                  size="small"
                  className="outline-row-icon-btn"
                  icon={<SisternodeOutlined />}
                  disabled={actionsDisabled}
                  onClick={(e) => {
                    e.stopPropagation();
                    onAddSibling(key);
                  }}
                />
              </Tooltip>
              <Tooltip title="即将支持">
                <span className="outline-row-action-disabled">
                  <Button
                    type="text"
                    size="small"
                    className="outline-row-icon-btn"
                    icon={<StarOutlined />}
                    disabled
                  />
                </span>
              </Tooltip>
              <Tooltip title="删除">
                <Button
                  type="text"
                  size="small"
                  className="outline-row-icon-btn"
                  danger
                  icon={<DeleteOutlined />}
                  disabled={actionsDisabled}
                  onClick={(e) => {
                    e.stopPropagation();
                    onRemove(key);
                  }}
                />
              </Tooltip>
              <Tooltip title="即将支持">
                <span
                  className="outline-drag-handle"
                  onClick={(e) => e.stopPropagation()}
                  aria-hidden
                >
                  <HolderOutlined />
                </span>
              </Tooltip>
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

async function waitJob(jobId: string) {
  try {
    return await waitJobTerminalViaSse(jobId);
  } catch {
    return pollJobUntilDone(jobId);
  }
}

/**
 * Step3：左「目录编写方向」→ 右「预览目录」两段式生成（对齐小晓 IA；Job+轮询）。
 */
export function WritingOutlinePage() {
  const { id = '' } = useParams();
  const navigate = useNavigate();
  const [tree, setTree] = useState<OutlineNodePublic[]>([]);
  const [directions, setDirections] = useState<OutlineDirectionPublic[]>([]);
  const [projectTitle, setProjectTitle] = useState('');
  const [loading, setLoading] = useState(true);
  const [genPhase, setGenPhase] = useState<GenPhase>('idle');
  const [saving, setSaving] = useState(false);
  const [empty, setEmpty] = useState(true);
  const [editId, setEditId] = useState<string | null>(null);
  const [editTitle, setEditTitle] = useState('');
  const [scoreItems, setScoreItems] = useState<ScoreItem[]>([]);
  const [editDir, setEditDir] = useState<OutlineDirectionPublic | null>(null);
  const [batchEditOpen, setBatchEditOpen] = useState(false);
  /** 左栏「目录编写方向」折叠，默认展开（对齐小晓） */
  const [dirPanelOpen, setDirPanelOpen] = useState(true);
  /** 预览树展开键（层级操作） */
  const [expandedKeys, setExpandedKeys] = useState<Key[]>([]);

  const generating = genPhase !== 'idle';

  const openDirectionEditor = (d: OutlineDirectionPublic) => {
    setEditDir(d);
  };

  const onDirectionApplied = (updated: OutlineDirectionPublic, outline?: OutlineTreePublic) => {
    setDirections((prev) => prev.map((d) => (d.id === updated.id ? updated : d)));
    if (outline) {
      setTree(outline.nodes);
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
      setEmpty(data.nodes.length === 0);
      try {
        const parse = await getParseResult(id);
        setScoreItems(coerceScoreItems(parse.scores));
      } catch (parseErr) {
        if (!(parseErr instanceof ApiError && parseErr.status === 404)) {
          const msg = parseErr instanceof ApiError ? parseErr.message : '评分项加载失败';
          message.warning(msg);
        }
        setScoreItems([]);
      }
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) {
        setTree([]);
        setEmpty(true);
      } else {
        const msg = err instanceof ApiError ? err.message : '加载失败';
        message.error(msg);
      }
    } finally {
      setLoading(false);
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
    void (async () => {
      await Promise.all([loadOutline(), loadDirections()]);
      if (!id) return;
      try {
        const p = await fetchProject(id);
        setProjectTitle(p.title || '');
      } catch {
        /* 标题可选 */
      }
    })();
  }, [id, loadOutline, loadDirections]);

  const plainTitleById = useMemo(() => {
    const m = new Map<string, string>();
    for (const n of flattenOutlineNodes(tree)) m.set(n.id, n.title);
    return m;
  }, [tree]);

  const levelById = useMemo(() => {
    const m = new Map<string, number>();
    for (const n of flattenOutlineNodes(tree)) m.set(n.id, n.level);
    return m;
  }, [tree]);

  const onAddChild = useCallback((parentId: string) => {
    setTree((prev) => addChildNode(prev, parentId));
    setEmpty(false);
  }, []);

  const onAddSibling = useCallback((nodeId: string) => {
    setTree((prev) => addSiblingAfter(prev, nodeId));
    setEmpty(false);
  }, []);

  const onRemoveNode = useCallback((nodeId: string) => {
    const runRemove = () => {
      setTree((prev) => {
        const next = removeNode(prev, nodeId);
        setEmpty(next.length === 0);
        return next;
      });
    };
    if (nodeHasDescendants(tree, nodeId)) {
      Modal.confirm({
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
    if (tree.length === 0) {
      message.warning('暂无目录可复制');
      return;
    }
    try {
      await navigator.clipboard.writeText(formatOutlineText(tree));
      message.success('已复制到剪贴板');
    } catch {
      message.error('复制失败');
    }
  }, [tree]);

  const onClearOutline = useCallback(() => {
    Modal.confirm({
      title: '删除目录',
      content: '将清空预览目录（需点击保存后才会写入服务端）',
      okText: '删除',
      okButtonProps: { danger: true },
      cancelText: '取消',
      onOk: () => {
        setTree([]);
        setEmpty(true);
        setExpandedKeys([]);
      },
    });
  }, []);

  const treeData = useMemo(() => {
    const base = toTreeData(tree, scoreItems);
    const plainTitle = (key: string) => plainTitleById.get(key) ?? '';
    return mapTreeEditable({
      nodes: base,
      editId,
      editTitle,
      plainTitle,
      setEditId,
      setEditTitle,
      onCommit: (nodeId, title) => setTree((prev) => updateTitleInTree(prev, nodeId, title)),
      onAddChild,
      onAddSibling,
      onRemove: onRemoveNode,
      nodeLevel: (id) => levelById.get(id) ?? 1,
      actionsDisabled: generating,
    });
  }, [
    tree,
    scoreItems,
    editId,
    editTitle,
    plainTitleById,
    levelById,
    onAddChild,
    onAddSibling,
    onRemoveNode,
    generating,
  ]);

  const nodeCount = useMemo(() => flattenOutlineNodes(tree).length, [tree]);
  const leafCount = useMemo(() => countLeaves(tree), [tree]);
  /** 与小晓统计口径对齐：单段 1200、每页 625 */
  const SEGMENT_WORDS = 1200;
  const PAGE_WORDS = 625;
  const estWords = leafCount * SEGMENT_WORDS;
  const estPages = leafCount === 0 ? 0 : Math.ceil(estWords / PAGE_WORDS);

  const allNodeKeys = useMemo(
    () => flattenOutlineNodes(tree).map((n) => n.id),
    [tree],
  );

  /** 展开 level < maxVisible 的节点，使「展示 N 级」时第 N 级可见 */
  const keysToShowLevel = useCallback(
    (maxVisibleLevel: number) =>
      flattenOutlineNodes(tree)
        .filter((n) => n.level < maxVisibleLevel)
        .map((n) => n.id),
    [tree],
  );

  useEffect(() => {
    setExpandedKeys(allNodeKeys);
  }, [allNodeKeys]);

  const coverage = useMemo(
    () => computeScoreCoverage(scoreItems, tree),
    [scoreItems, tree],
  );

  const coverageMeta =
    coverage.total > 0 ? `评分映射 ${coverage.mapped}/${coverage.total}` : null;

  const statusHint =
    genPhase === 'directions'
      ? '编写方向生成中，请勿离开…'
      : genPhase === 'tree'
        ? '预览目录生成中，请勿离开…'
        : null;

  const onGenerate = async () => {
    if (!id) return;
    setGenPhase('directions');
    try {
      const { job_id: dirJobId } = await generateOutlineDirections(id);
      await loadDirections();
      const dirPoll = window.setInterval(() => {
        void loadDirections();
      }, 800);
      let dirJob;
      try {
        dirJob = await waitJob(dirJobId);
      } finally {
        window.clearInterval(dirPoll);
      }
      if (dirJob.status === 'failed') {
        message.error(dirJob.error || '编写方向生成失败');
        await loadDirections();
        return;
      }
      await loadDirections();

      setGenPhase('tree');
      const { job_id: treeJobId } = await generateOutline(id);
      const treeJob = await waitJob(treeJobId);
      if (treeJob.status === 'failed') {
        message.error(treeJob.error || '目录树生成失败，可手动编辑后保存');
        return;
      }
      const unmapped = treeJob.result?.unmapped_score_ids;
      if (Array.isArray(unmapped) && unmapped.length > 0) {
        message.warning(`${unmapped.length} 项评分未映射到目录`);
      }
      await loadOutline();
      message.success('目录已生成');
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '生成失败';
      message.error(msg);
    } finally {
      setGenPhase('idle');
    }
  };

  const onSave = async () => {
    if (!id) return;
    setSaving(true);
    try {
      const nodes = flattenOutlineNodes(tree);
      await saveOutline(id, { nodes });
      message.success('已保存');
      setEmpty(nodes.length === 0);
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '保存失败';
      message.error(msg);
    } finally {
      setSaving(false);
    }
  };

  const onConfirmNext = async () => {
    if (!id) return;
    if (nodeCount === 0) {
      message.warning('请先生成或编写目录');
      return;
    }
    setSaving(true);
    try {
      await saveOutline(id, { nodes: flattenOutlineNodes(tree) });
      await confirmOutline(id);
      navigate(`/bids/${id}/write`);
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '无法进入下一步';
      message.error(msg);
    } finally {
      setSaving(false);
    }
  };

  const hasDirections = directions.length > 0;
  const dirsFilled = directions.some((d) => d.content_md.trim());

  return (
    <WritingShell
      step="outline"
      bidId={id}
      reached="outline"
      footer={
        <WritingFooterBar
          left={
            <Dropdown
              menu={{
                items: [
                  {
                    key: 'plan',
                    label: '生成项目规划',
                    onClick: () => navigate(`/bids/${id}/plan`),
                  },
                ],
              }}
            >
              <Button icon={<DownOutlined />}>回退</Button>
            </Dropdown>
          }
          center={
            generating ? (
              <span className="meta">{statusHint}</span>
            ) : (
              <Space>
                <Button icon={<ReloadOutlined />} onClick={() => void onGenerate()}>
                  {empty && !dirsFilled ? '生成目录' : '重新生成'}
                </Button>
                <Tooltip title="即将支持">
                  <span>
                    <Button disabled>一键差异化</Button>
                  </span>
                </Tooltip>
                <Button type="primary" loading={saving} onClick={() => void onConfirmNext()}>
                  下一步：生成方案正文
                </Button>
                <Button onClick={() => void onSave()} loading={saving} disabled={generating}>
                  保存
                </Button>
              </Space>
            )
          }
        />
      }
    >
      <Spin spinning={loading} className="outline-spin" wrapperClassName="outline-spin">
        <div className="writing-split has-aside outline-layout">
          <aside className="wc-side-nav outline-dir-nav">
            <div className="wc-side-title" title={projectTitle}>
              {projectTitle || '本方案'}
            </div>
            <div className="outline-dir-panel">
              <div className="outline-dir-panel-head">
                <span className="outline-dir-panel-title">目录编写方向</span>
                <div className="outline-dir-panel-actions">
                  <Button
                    type="link"
                    size="small"
                    className="outline-dir-edit-all"
                    icon={<EditOutlined />}
                    disabled={generating || !hasDirections}
                    onClick={() => {
                      if (!hasDirections) return;
                      setDirPanelOpen(true);
                      setBatchEditOpen(true);
                    }}
                  >
                    编辑
                  </Button>
                  <button
                    type="button"
                    className="outline-dir-panel-toggle"
                    aria-label={dirPanelOpen ? '收起' : '展开'}
                    onClick={() => setDirPanelOpen((v) => !v)}
                  >
                    {dirPanelOpen ? <DownOutlined /> : <RightOutlined />}
                  </button>
                </div>
              </div>
              {dirPanelOpen ? (
                hasDirections ? (
                  <ul className="outline-dir-list">
                    {directions.map((d, idx) => (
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
                              : ''}
                          </span>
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
                )
              ) : null}
            </div>
          </aside>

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
                          disabled: tree.length === 0,
                          onClick: () => setExpandedKeys(allNodeKeys),
                        },
                        {
                          key: 'collapse-all',
                          label: '折叠全部',
                          disabled: tree.length === 0,
                          onClick: () => setExpandedKeys([]),
                        },
                        {
                          key: 'show-l2',
                          label: '展示二级',
                          disabled: tree.length === 0,
                          onClick: () => setExpandedKeys(keysToShowLevel(2)),
                        },
                        {
                          key: 'show-l3',
                          label: '展示三级',
                          disabled: tree.length === 0,
                          onClick: () => setExpandedKeys(keysToShowLevel(3)),
                        },
                      ],
                    }}
                  >
                    <Button size="small" disabled={generating || tree.length === 0}>
                      层级操作 <DownOutlined />
                    </Button>
                  </Dropdown>
                  <Button
                    size="small"
                    icon={<CopyOutlined />}
                    disabled={generating}
                    onClick={() => void onCopyOutline()}
                  >
                    复制目录
                  </Button>
                  <Button
                    size="small"
                    danger
                    icon={<DeleteOutlined />}
                    disabled={generating || tree.length === 0}
                    onClick={onClearOutline}
                  >
                    删除目录
                  </Button>
                </Space>
              </div>
              <div className="outline-preview-stats">
                <div className="outline-stat-row">
                  <span className="outline-stat-item">
                    <span className="outline-stat-label">全部节点</span>
                    <span className="outline-stat-value">{nodeCount}</span>
                    <span className="outline-stat-unit">个</span>
                  </span>
                  <span className="outline-stat-item">
                    <span className="outline-stat-label">预估字数</span>
                    <span className="outline-stat-value">{estWords.toLocaleString()}</span>
                    <span className="outline-stat-hint">（单段 {SEGMENT_WORDS} 字）</span>
                  </span>
                </div>
                <div className="outline-stat-row">
                  <span className="outline-stat-item">
                    <span className="outline-stat-label">正文节点</span>
                    <span className="outline-stat-value">{leafCount}</span>
                    <span className="outline-stat-unit">个</span>
                  </span>
                  <span className="outline-stat-item">
                    <span className="outline-stat-label">预估页数</span>
                    <span className="outline-stat-value">{estPages}</span>
                    <span className="outline-stat-hint">（每页 {PAGE_WORDS} 字）</span>
                  </span>
                </div>
                {coverageMeta ? (
                  <div className="outline-stat-row outline-stat-coverage meta">{coverageMeta}</div>
                ) : null}
              </div>
            </div>
            {coverage.total > 0 && coverage.mapped < coverage.total ? (
              <Alert
                type="warning"
                showIcon
                closable
                style={{ margin: '0 12px 8px' }}
                message={
                  coverage.unmappedItems.length <= 3
                    ? `未映射：${coverage.unmappedItems.map((it) => it.name).join('、')}`
                    : `未映射 ${coverage.unmappedItems.length} 项（${coverage.unmappedItems
                        .slice(0, 2)
                        .map((it) => it.name)
                        .join('、')}…）`
                }
              />
            ) : null}
            <div className="outline-tree-wrap">
              {tree.length > 0 ? (
                <Tree
                  showLine
                  blockNode
                  selectable={false}
                  treeData={treeData}
                  expandedKeys={expandedKeys}
                  onExpand={(keys) => setExpandedKeys(keys)}
                />
              ) : (
                <span className="meta">
                  {genPhase === 'tree' ? '目录树生成中…' : '暂无目录节点'}
                </span>
              )}
            </div>
          </div>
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
    </WritingShell>
  );
}
