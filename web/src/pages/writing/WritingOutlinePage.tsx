import { DownOutlined, ReloadOutlined } from '@ant-design/icons';
import { Alert, Button, Dropdown, Input, Modal, Space, Spin, Tag, Tree, message } from 'antd';
import type { DataNode } from 'antd/es/tree';
import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react';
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
  updateOutlineDirection,
  waitJobTerminalViaSse,
  type OutlineDirectionPublic,
  type OutlineNodePublic,
} from '../../api/client';
import { WritingFooterBar, WritingShell } from '../../layouts/WritingShell';
import {
  computeScoreCoverage,
  nodeScoreTagSummary,
  resolveScoresByRefs,
  shortScoreName,
} from '../../utils/scoreCoverage';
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

function mapTreeEditable(
  nodes: DataNode[],
  editId: string | null,
  editTitle: string,
  plainTitle: (key: string) => string,
  setEditId: (id: string | null) => void,
  setEditTitle: (t: string) => void,
  onCommit: (id: string, title: string) => void,
): DataNode[] {
  return nodes.map((node) => ({
    ...node,
    title:
      editId === node.key ? (
        <Input
          size="small"
          value={editTitle}
          autoFocus
          onChange={(e) => setEditTitle(e.target.value)}
          onBlur={() => {
            const fallback = plainTitle(String(node.key));
            if (editId) onCommit(editId, editTitle.trim() || fallback);
            setEditId(null);
          }}
          onPressEnter={() => {
            const fallback = plainTitle(String(node.key));
            if (editId) onCommit(editId, editTitle.trim() || fallback);
            setEditId(null);
          }}
        />
      ) : (
        <span
          role="button"
          tabIndex={0}
          onDoubleClick={() => {
            setEditId(String(node.key));
            setEditTitle(plainTitle(String(node.key)));
          }}
        >
          {node.title as ReactNode}
        </span>
      ),
    children: node.children
      ? mapTreeEditable(
          node.children,
          editId,
          editTitle,
          plainTitle,
          setEditId,
          setEditTitle,
          onCommit,
        )
      : undefined,
  }));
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
  const [editDirText, setEditDirText] = useState('');

  const generating = genPhase !== 'idle';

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

  const treeData = useMemo(() => {
    const base = toTreeData(tree, scoreItems);
    const plainTitle = (key: string) => plainTitleById.get(key) ?? '';
    return mapTreeEditable(
      base,
      editId,
      editTitle,
      plainTitle,
      setEditId,
      setEditTitle,
      (nodeId, title) => setTree((prev) => updateTitleInTree(prev, nodeId, title)),
    );
  }, [tree, scoreItems, editId, editTitle, plainTitleById]);

  const nodeCount = useMemo(() => flattenOutlineNodes(tree).length, [tree]);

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

  const onSaveDirection = async () => {
    if (!id || !editDir) return;
    setSaving(true);
    try {
      const updated = await updateOutlineDirection(id, editDir.id, {
        title: editDir.title,
        content_md: editDirText,
      });
      setDirections((prev) => prev.map((d) => (d.id === updated.id ? updated : d)));
      setEditDir(null);
      message.success('已更新编写方向');
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '保存失败';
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
            <div className="outline-dir-head">目录编写方向</div>
            {hasDirections ? (
              <ul className="outline-dir-list">
                {directions.map((d, idx) => (
                  <li key={d.id} className="outline-dir-item">
                    <div className="outline-dir-item-main">
                      <span className="outline-dir-index">第{idx + 1}章</span>
                      <span className="outline-dir-title" title={d.title}>
                        {d.title}
                      </span>
                      {d.content_md.trim() ? (
                        <span className="outline-dir-excerpt meta">{d.content_md.trim()}</span>
                      ) : generating && genPhase === 'directions' ? (
                        <span className="meta">生成中…</span>
                      ) : null}
                    </div>
                    <Button
                      type="link"
                      size="small"
                      disabled={generating}
                      onClick={() => {
                        setEditDir(d);
                        setEditDirText(d.content_md);
                      }}
                    >
                      修改
                    </Button>
                  </li>
                ))}
              </ul>
            ) : (
              <div className="meta outline-dir-empty">
                {generating ? '正在准备章节…' : '生成后将在此展示各章编写方向'}
              </div>
            )}
          </aside>

          <div className="wc-doc-panel">
            <div className="wc-doc-head">
              <strong>预览目录</strong>
              <Space size="middle" className="meta">
                <span>节点 {nodeCount}</span>
                {coverageMeta ? <span>{coverageMeta}</span> : null}
              </Space>
            </div>
            {empty ? (
              <Alert
                type="info"
                showIcon
                message="生成目录后可在此编辑方案目录"
                style={{ marginBottom: 12 }}
              />
            ) : null}
            {coverage.total > 0 && coverage.mapped < coverage.total ? (
              <Alert
                type="warning"
                showIcon
                closable
                style={{ margin: '0 0 12px' }}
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
                <Tree showLine defaultExpandAll selectable={false} treeData={treeData} blockNode />
              ) : (
                <span className="meta">
                  {genPhase === 'tree' ? '目录树生成中…' : '暂无目录节点'}
                </span>
              )}
            </div>
          </div>
        </div>
      </Spin>

      <Modal
        title={editDir ? `修改 · 第${(editDir.sort ?? 0) + 1}章` : '修改编写方向'}
        open={Boolean(editDir)}
        onCancel={() => setEditDir(null)}
        onOk={() => void onSaveDirection()}
        confirmLoading={saving}
        okText="保存"
        destroyOnClose
      >
        {editDir ? (
          <Space direction="vertical" style={{ width: '100%' }} size="middle">
            <div>
              <div className="meta" style={{ marginBottom: 6 }}>
                章标题
              </div>
              <Input
                value={editDir.title}
                onChange={(e) => setEditDir({ ...editDir, title: e.target.value })}
              />
            </div>
            <div>
              <div className="meta" style={{ marginBottom: 6 }}>
                编写方向
              </div>
              <Input.TextArea
                value={editDirText}
                onChange={(e) => setEditDirText(e.target.value)}
                autoSize={{ minRows: 6, maxRows: 16 }}
                placeholder="本章写作要点、响应重点…"
              />
            </div>
          </Space>
        ) : null}
      </Modal>
    </WritingShell>
  );
}
