import { DownOutlined, ReloadOutlined } from '@ant-design/icons';
import { Alert, Button, Dropdown, Input, Space, Spin, Tree, message } from 'antd';
import type { DataNode } from 'antd/es/tree';
import { useCallback, useEffect, useMemo, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import {
  ApiError,
  confirmOutline,
  flattenOutlineNodes,
  generateOutline,
  getOutline,
  pollJobUntilDone,
  saveOutline,
  type OutlineNodePublic,
} from '../../api/client';
import { WritingFooterBar, WritingShell } from '../../layouts/WritingShell';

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

function mapTreeEditable(
  nodes: DataNode[],
  editId: string | null,
  editTitle: string,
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
            if (editId) onCommit(editId, editTitle.trim() || String(node.title));
            setEditId(null);
          }}
          onPressEnter={() => {
            if (editId) onCommit(editId, editTitle.trim() || String(node.title));
            setEditId(null);
          }}
        />
      ) : (
        <span
          role="button"
          tabIndex={0}
          onDoubleClick={() => {
            setEditId(String(node.key));
            setEditTitle(String(node.title));
          }}
        >
          {node.title as string}
        </span>
      ),
    children: node.children
      ? mapTreeEditable(
          node.children,
          editId,
          editTitle,
          setEditId,
          setEditTitle,
          onCommit,
        )
      : undefined,
  }));
}

export function WritingOutlinePage() {
  const { id = '' } = useParams();
  const navigate = useNavigate();
  const [tree, setTree] = useState<OutlineNodePublic[]>([]);
  const [loading, setLoading] = useState(true);
  const [generating, setGenerating] = useState(false);
  const [saving, setSaving] = useState(false);
  const [empty, setEmpty] = useState(true);
  const [editId, setEditId] = useState<string | null>(null);
  const [editTitle, setEditTitle] = useState('');

  const loadOutline = useCallback(async () => {
    if (!id) return;
    setLoading(true);
    try {
      const data = await getOutline(id);
      setTree(data.nodes);
      setEmpty(data.nodes.length === 0);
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
    void loadOutline();
  }, [loadOutline]);

  const treeData = useMemo(() => {
    const base = toTreeData(tree);
    return mapTreeEditable(
      base,
      editId,
      editTitle,
      setEditId,
      setEditTitle,
      (nodeId, title) => setTree((prev) => updateTitleInTree(prev, nodeId, title)),
    );
  }, [tree, editId, editTitle]);

  const nodeCount = useMemo(() => flattenOutlineNodes(tree).length, [tree]);

  const onGenerate = async () => {
    if (!id) return;
    setGenerating(true);
    try {
      const { job_id } = await generateOutline(id);
      const job = await pollJobUntilDone(job_id);
      if (job.status === 'failed') {
        message.error(job.error || '生成失败，可手动编辑后保存');
        return;
      }
      await loadOutline();
      message.success('目录已生成');
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '生成失败';
      message.error(msg);
    } finally {
      setGenerating(false);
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
            <Space>
              <Button icon={<ReloadOutlined />} loading={generating} onClick={() => void onGenerate()}>
                {empty ? '生成目录' : '重新生成'}
              </Button>
              <Button type="primary" size="large" loading={saving} onClick={() => void onConfirmNext()}>
                下一步：生成方案正文
              </Button>
            </Space>
          }
          right={
            <Button onClick={() => void onSave()} loading={saving}>
              保存
            </Button>
          }
        />
      }
    >
      <Spin spinning={loading || generating}>
        <div className="wc-doc-panel">
          {empty ? (
            <Alert
              type="info"
              showIcon
              message="尚无方案目录"
              description="可点击「生成目录」，或先在规划页确认后再生成。失败时可联系管理员配置模型，或后续版本支持手动录入。"
              style={{ marginBottom: 12 }}
            />
          ) : null}
          <div className="wc-doc-head">
            <strong>预览目录</strong>
            <span className="meta">节点 {nodeCount}</span>
          </div>
          <div className="outline-tree-wrap">
            {tree.length > 0 ? (
              <Tree showLine defaultExpandAll selectable={false} treeData={treeData} blockNode />
            ) : (
              <span className="meta">暂无目录节点</span>
            )}
          </div>
        </div>
      </Spin>
    </WritingShell>
  );
}
