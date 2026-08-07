import { Button, Input, InputNumber, Modal, Select, message } from 'antd';
import { useEffect, useMemo, useState } from 'react';
import {
  ApiError,
  outlineAiDiff,
  outlineAiExpand,
  outlineAiOptimize,
  pollJobUntilDone,
  waitJobTerminalViaSse,
  type OutlineAiJobResult,
  type OutlineAiPreviewNode,
  type OutlineNodePublic,
} from '../api/client';
import { formatOutlineText, type OutlinePreviewNode } from '../utils/outlineTreeOps';

const STYLE_OPTS = [
  { value: '通用', label: '通用' },
  { value: '简洁', label: '简洁' },
  { value: '专业', label: '专业' },
  { value: '拆解', label: '拆解' },
  { value: '承诺', label: '承诺' },
];

export type OutlineAiEditMode = 'add_child' | 'add_sibling' | 'optimize' | 'diff';

type Props = {
  open: boolean;
  projectId: string;
  mode: OutlineAiEditMode;
  /** null = 一键差异化（全部 L1） */
  nodeId: string | null;
  sourceTree: OutlineNodePublic[];
  sourceNode: OutlineNodePublic | null;
  onCancel: () => void;
  onApply: (preview: OutlineAiPreviewNode[], mode: OutlineAiEditMode, nodeId: string | null) => void;
};

function modeTitle(mode: OutlineAiEditMode, nodeId: string | null): string {
  if (mode === 'add_child') return '增加子节点';
  if (mode === 'add_sibling') return '增加同级节点';
  if (mode === 'optimize') return '目录优化';
  return nodeId ? '差异化' : '一键差异化';
}

async function waitJob(jobId: string) {
  try {
    return await waitJobTerminalViaSse(jobId);
  } catch {
    return pollJobUntilDone(jobId);
  }
}

function previewToOutline(nodes: OutlinePreviewNode[]): OutlineNodePublic[] {
  return nodes.map((n, idx) => ({
    id: `preview-${idx}-${n.title}`,
    parent_id: null,
    title: n.title,
    level: n.level ?? 1,
    target_words: 0,
    sort: n.sort ?? idx,
    children: previewToOutline(n.children ?? []),
  }));
}

function parseJobNodes(result: unknown): OutlineAiPreviewNode[] {
  if (!result || typeof result !== 'object') return [];
  const nodes = (result as OutlineAiJobResult).nodes;
  if (!Array.isArray(nodes)) return [];
  return nodes.filter(
    (x): x is OutlineAiPreviewNode =>
      x != null && typeof x === 'object' && typeof (x as OutlineAiPreviewNode).title === 'string',
  );
}

function sourceSubtreeText(
  mode: OutlineAiEditMode,
  nodeId: string | null,
  sourceTree: OutlineNodePublic[],
  sourceNode: OutlineNodePublic | null,
): string {
  if (mode === 'diff' && !nodeId) {
    return formatOutlineText(sourceTree);
  }
  if (!sourceNode) return '';
  return formatOutlineText([sourceNode]);
}

export function OutlineAiEditModal({
  open,
  projectId,
  mode,
  nodeId,
  sourceTree,
  sourceNode,
  onCancel,
  onApply,
}: Props) {
  const [catalogStyle, setCatalogStyle] = useState('通用');
  const [userRequire, setUserRequire] = useState('');
  const [maxDepth, setMaxDepth] = useState(2);
  const [count, setCount] = useState(3);
  const [startLevel, setStartLevel] = useState(1);
  const [preview, setPreview] = useState<OutlineAiPreviewNode[]>([]);
  const [generating, setGenerating] = useState(false);

  const isExpand = mode === 'add_child' || mode === 'add_sibling';
  const isCompare = mode === 'optimize' || mode === 'diff';
  const busy = generating;

  useEffect(() => {
    if (!open) return;
    setCatalogStyle('通用');
    setUserRequire('');
    setMaxDepth(2);
    setCount(3);
    setStartLevel(sourceNode?.level ?? 1);
    setPreview([]);
  }, [open, mode, nodeId, sourceNode?.level]);

  const originalText = useMemo(
    () => sourceSubtreeText(mode, nodeId, sourceTree, sourceNode),
    [mode, nodeId, sourceTree, sourceNode],
  );

  const previewText = useMemo(() => {
    if (!preview.length) return '';
    return formatOutlineText(previewToOutline(preview));
  }, [preview]);

  const onGenerate = async () => {
    if (!projectId) return;
    if (mode === 'optimize' && !userRequire.trim()) {
      message.warning('请填写优化要求');
      return;
    }
    if ((mode === 'add_child' || mode === 'add_sibling' || (mode === 'diff' && nodeId)) && !nodeId) {
      message.warning('缺少目标节点');
      return;
    }

    setGenerating(true);
    try {
      let jobId = '';
      if (mode === 'add_child' || mode === 'add_sibling') {
        const resp = await outlineAiExpand(projectId, {
          mode,
          node_id: nodeId!,
          user_require: userRequire.trim(),
          catalog_style: catalogStyle,
          max_depth: maxDepth,
          count,
        });
        jobId = resp.job_id;
      } else if (mode === 'optimize') {
        const resp = await outlineAiOptimize(projectId, {
          node_id: nodeId!,
          user_require: userRequire.trim(),
          catalog_style: catalogStyle,
        });
        jobId = resp.job_id;
      } else {
        const resp = await outlineAiDiff(projectId, {
          node_id: nodeId,
          user_require: userRequire.trim(),
          catalog_style: catalogStyle,
          start_level: startLevel,
        });
        jobId = resp.job_id;
      }

      const job = await waitJob(jobId);
      if (job.status === 'failed') {
        message.error(job.error || '生成失败');
        return;
      }
      const nodes = parseJobNodes(job.result);
      if (!nodes.length) {
        message.error('模型未返回可用目录');
        return;
      }
      setPreview(nodes);
      message.success('预览已生成');
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '生成失败';
      message.error(msg);
    } finally {
      setGenerating(false);
    }
  };

  const onConfirm = () => {
    if (!preview.length) {
      message.warning('请先生成预览');
      return;
    }
    onApply(preview, mode, nodeId);
  };

  return (
    <Modal
      title={modeTitle(mode, nodeId)}
      open={open}
      width={isCompare ? 820 : 720}
      destroyOnClose
      onCancel={onCancel}
      rootClassName="outline-ai-edit-modal-root"
      footer={[
        <Button key="cancel" onClick={onCancel} disabled={busy}>
          取消
        </Button>,
        <Button key="gen" type="default" loading={generating} onClick={() => void onGenerate()}>
          生成
        </Button>,
        <Button
          key="apply"
          type="primary"
          disabled={!preview.length || busy}
          onClick={onConfirm}
        >
          确认应用
        </Button>,
      ]}
    >
      <div className={`outline-ai-edit-modal${isCompare ? ' is-compare' : ''}`}>
        <div className="outline-ai-edit-modal-form">
          <div className="outline-ai-edit-field">
            <label className="outline-ai-edit-label">目录风格</label>
            <Select
              value={catalogStyle}
              options={STYLE_OPTS}
              style={{ width: '100%' }}
              onChange={setCatalogStyle}
              disabled={busy}
            />
          </div>

          <div className="outline-ai-edit-field outline-ai-edit-field-grow">
            <label className="outline-ai-edit-label">
              {mode === 'optimize' ? '优化要求（必填）' : '补充要求（可选）'}
            </label>
            <Input.TextArea
              value={userRequire}
              rows={isExpand ? 4 : 5}
              maxLength={5000}
              showCount
              placeholder={
                mode === 'optimize'
                  ? '说明希望如何优化标题与结构'
                  : '可选：补充生成侧重点'
              }
              onChange={(e) => setUserRequire(e.target.value)}
              disabled={busy}
            />
          </div>

          {isExpand ? (
            <div className="outline-ai-edit-row">
              <div className="outline-ai-edit-field outline-ai-edit-field-inline">
                <label className="outline-ai-edit-label">生成数量</label>
                <InputNumber
                  min={1}
                  max={20}
                  value={count}
                  style={{ width: '100%' }}
                  onChange={(v) => setCount(typeof v === 'number' ? v : 3)}
                  disabled={busy}
                />
              </div>
              <div className="outline-ai-edit-field outline-ai-edit-field-inline">
                <label className="outline-ai-edit-label">相对深度</label>
                <InputNumber
                  min={1}
                  max={5}
                  value={maxDepth}
                  style={{ width: '100%' }}
                  onChange={(v) => setMaxDepth(typeof v === 'number' ? v : 2)}
                  disabled={busy}
                />
              </div>
            </div>
          ) : null}

          {mode === 'diff' ? (
            <div className="outline-ai-edit-field outline-ai-edit-field-inline">
              <label className="outline-ai-edit-label">起始层级</label>
              <InputNumber
                min={1}
                max={6}
                value={startLevel}
                style={{ width: 120 }}
                onChange={(v) => setStartLevel(typeof v === 'number' ? v : 1)}
                disabled={busy}
              />
            </div>
          ) : null}
        </div>

        {isCompare ? (
          <div className="outline-ai-edit-compare">
            <div className="outline-ai-edit-panel">
              <div className="outline-ai-edit-panel-title">原目录</div>
              <pre className="outline-ai-edit-panel-body">{originalText || '（空）'}</pre>
            </div>
            <div className="outline-ai-edit-panel">
              <div className="outline-ai-edit-panel-title">预览</div>
              <pre className="outline-ai-edit-panel-body">
                {previewText || '点击「生成」后在此预览'}
              </pre>
            </div>
          </div>
        ) : (
          <div className="outline-ai-edit-panel outline-ai-edit-panel-single">
            <div className="outline-ai-edit-panel-title">预览</div>
            <pre className="outline-ai-edit-panel-body">
              {previewText || '点击「生成」后在此预览'}
            </pre>
          </div>
        )}
      </div>
    </Modal>
  );
}
