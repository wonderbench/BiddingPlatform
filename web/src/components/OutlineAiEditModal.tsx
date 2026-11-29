import { RightOutlined, ThunderboltOutlined } from '@ant-design/icons';
import { Button, Empty, Input, InputNumber, Modal, Select, message } from 'antd';
import { useMemo, useState } from 'react';
import { useResetKey } from '../hooks/useResetKey';
import {
  ApiError,
  outlineAiDiff,
  outlineAiExpand,
  outlineAiOptimize,
  waitJobTerminal,
  type OutlineAiJobResult,
  type OutlineAiPreviewNode,
  type OutlineNodePublic,
} from '../api/client';
import { formatOutlineText, type OutlinePreviewNode } from '../utils/outlineTreeOps';
import { OutlineMiniTree } from './OutlineMiniTree';
import { previewToMini, toMiniNodes, type MiniNode } from './outlineMiniNodes';
import { StyleCards } from './StyleCards';
import { STYLE_OPTS } from './styleOptions';

export type OutlineAiEditMode = 'add_child' | 'add_sibling' | 'optimize' | 'diff';

function modeTitle(mode: OutlineAiEditMode, nodeId: string | null): string {
  if (mode === 'add_child') return '增加子节点';
  if (mode === 'add_sibling') return '增加同级节点';
  if (mode === 'optimize') return '目录优化';
  return nodeId ? '差异化' : '一键差异化';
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

export function OutlineAiEditModal(props: Props) {
  const key = useResetKey(props.open, [props.mode, props.nodeId, props.sourceNode?.level]);
  return <OutlineAiEditModalContent key={key} {...props} />;
}

function OutlineAiEditModalContent({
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
  // 外层以 key 在打开/模式/节点变化时重挂载，初值即重置结果
  const [startLevel, setStartLevel] = useState(sourceNode?.level ?? 1);
  const [preview, setPreview] = useState<OutlineAiPreviewNode[]>([]);
  const [generating, setGenerating] = useState(false);

  const isExpand = mode === 'add_child' || mode === 'add_sibling';
  const isDiff = mode === 'diff';
  const isCompare = mode === 'optimize' || isDiff;
  const busy = generating;
  const anchorLevel = sourceNode?.level ?? 1;

  const originalMini = useMemo((): MiniNode[] => {
    if (isDiff && !nodeId) return toMiniNodes(sourceTree);
    if (!sourceNode) return [];
    return toMiniNodes([sourceNode]);
  }, [isDiff, nodeId, sourceTree, sourceNode]);

  const previewMini = useMemo(() => {
    if (!preview.length) return [];
    if (isDiff && nodeId && sourceNode) {
      // 节点差异化返回的是替换子节点，预览时挂回锚点标题便于对照
      return [
        {
          id: `anchor-${sourceNode.id}`,
          title: sourceNode.title,
          level: sourceNode.level,
          children: previewToMini(preview, Math.min(6, sourceNode.level + 1)),
        },
      ];
    }
    return previewToMini(preview, 1);
  }, [preview, isDiff, nodeId, sourceNode]);

  const originalText = useMemo(() => {
    if (isDiff && !nodeId) return formatOutlineText(sourceTree);
    if (!sourceNode) return '';
    return formatOutlineText([sourceNode]);
  }, [isDiff, nodeId, sourceTree, sourceNode]);

  const previewText = useMemo(() => {
    if (!preview.length) return '';
    return formatOutlineText(previewToOutline(preview));
  }, [preview]);

  const levelTip = useMemo(() => {
    const lv = startLevel;
    return `当前为${lv}级目录，可差异化${lv}级及以下子节点`;
  }, [startLevel]);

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

      const job = await waitJobTerminal(jobId, {
        onUpdate: (j) => {
          const nodes = parseJobNodes(j.result);
          if (nodes.length) setPreview(nodes);
        },
      });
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
      message.warning(isDiff ? '请先生成差异化目录' : '请先生成预览');
      return;
    }
    onApply(preview, mode, nodeId);
  };

  const footer = isDiff
    ? [
        <Button key="cancel" onClick={onCancel} disabled={busy}>
          取消
        </Button>,
        <Button
          key="apply"
          type="primary"
          disabled={!preview.length || busy}
          onClick={onConfirm}
        >
          确认更新
        </Button>,
      ]
    : [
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
      ];

  return (
    <Modal
      title={modeTitle(mode, nodeId)}
      open={open}
      width={isDiff ? 980 : isCompare ? 820 : 720}
      destroyOnClose
      onCancel={onCancel}
      rootClassName={`outline-ai-edit-modal-root${isDiff ? ' is-diff' : ''}`}
      footer={footer}
    >
      {isDiff ? (
        <div className="outline-ai-diff-modal">
          <div className="outline-ai-edit-field">
            <label className="outline-ai-edit-label">目录风格</label>
            <StyleCards value={catalogStyle} disabled={busy} onChange={setCatalogStyle} />
          </div>

          <div className="outline-ai-edit-field">
            <label className="outline-ai-edit-label">目录要求</label>
            <Input.TextArea
              value={userRequire}
              rows={3}
              maxLength={5000}
              showCount
              placeholder="请输入差异化要求"
              onChange={(e) => setUserRequire(e.target.value)}
              disabled={busy}
            />
          </div>

          <div className="outline-ai-diff-level-block">
            <div className="outline-ai-diff-level-head">
              <span className="outline-ai-edit-label">
                差异化层级
                <span className="outline-ai-diff-level-hint">（高亮的目录会进行差异化）</span>
              </span>
              <span className="outline-ai-diff-level-tip">{levelTip}</span>
            </div>
            <div className="outline-ai-diff-level-row">
              <InputNumber
                min={nodeId ? anchorLevel : 1}
                max={6}
                value={startLevel}
                onChange={(v) => {
                  const fallback = nodeId ? anchorLevel : 1;
                  setStartLevel(typeof v === 'number' ? v : fallback);
                }}
                disabled={busy}
              />
              <Button
                type="primary"
                icon={<ThunderboltOutlined />}
                loading={generating}
                onClick={() => void onGenerate()}
              >
                生成差异化目录
              </Button>
            </div>
          </div>

          <div className="outline-ai-diff-preview">
            <div className="outline-ai-diff-preview-title">差异化预览</div>
            <div className="outline-ai-diff-preview-body">
              <div className="outline-ai-edit-panel outline-ai-diff-panel">
                <div className="outline-ai-edit-panel-title">原目录</div>
                <div className="outline-ai-edit-panel-scroll">
                  <OutlineMiniTree nodes={originalMini} highlightFromLevel={startLevel} />
                </div>
              </div>
              <div className="outline-ai-diff-arrow" aria-hidden>
                <RightOutlined />
              </div>
              <div className="outline-ai-edit-panel outline-ai-diff-panel">
                <div className="outline-ai-edit-panel-title">差异化目录</div>
                <div className="outline-ai-edit-panel-scroll">
                  {previewMini.length ? (
                    <OutlineMiniTree nodes={previewMini} />
                  ) : (
                    <Empty
                      className="outline-ai-diff-empty"
                      image={Empty.PRESENTED_IMAGE_SIMPLE}
                      description="点击生成差异化目录后查看变化"
                    />
                  )}
                </div>
              </div>
            </div>
          </div>
        </div>
      ) : (
        <div className={`outline-ai-edit-modal${isCompare ? ' is-compare' : ''}`}>
          <div className="outline-ai-edit-modal-form">
            <div className="outline-ai-edit-field">
              <label className="outline-ai-edit-label">目录风格</label>
              {isCompare ? (
                <StyleCards value={catalogStyle} disabled={busy} onChange={setCatalogStyle} />
              ) : (
                <Select
                  value={catalogStyle}
                  options={STYLE_OPTS.map((o) => ({ value: o.value, label: o.label }))}
                  style={{ width: '100%' }}
                  onChange={setCatalogStyle}
                  disabled={busy}
                />
              )}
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
      )}
    </Modal>
  );
}
