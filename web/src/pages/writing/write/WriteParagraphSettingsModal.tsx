import { App, Button, Divider, Input, Modal, Select, Segmented } from 'antd';
import { useEffect, useMemo, useState } from 'react';
import {
  ApiError,
  fetchOutlineNodeKnowledgePolicy,
  writeAssist,
  type KnowledgeItemPublic,
  type OutlineNodeKnowledgeMode,
  type OutlineNodePublic,
  type WriteAssistField,
} from '../../../api/client';
import {
  DEFAULT_NODE_WRITE_META,
  SEGMENT_WORD_OPTIONS,
  snapSegmentWords,
  type NodeWriteMeta,
  type ParagraphMode,
  type WritingStyle,
} from './writeMeta';
import { buildKnowledgeSelectOptionGroups } from '../../knowledge/knowledgeLabels';
import styles from './WriteParagraphSettingsModal.module.css';

const PARAGRAPH_MODE_OPTS: {
  value: ParagraphMode;
  title: string;
  desc: string;
}[] = [
  {
    value: 'plain',
    title: '常规分段',
    desc: '仅包含正文段落，展示连续内容，不包含标题或列表结构。',
  },
  {
    value: 'titled',
    title: '标题分段',
    desc: '包含正文段落和段落小标题，搭建基础内容层级',
  },
  {
    value: 'composite',
    title: '复合分段',
    desc: '包含正文 + 多层级别小标题 + 无序列表，适配复杂结构化内容',
  },
];

const STYLE_OPTS: {
  value: WritingStyle;
  title: string;
  desc: string;
}[] = [
  { value: 'general', title: '通用型', desc: '客观规范表达突出方案逻辑' },
  { value: 'data', title: '数据型', desc: '以数据支撑强化方案可信度' },
  { value: 'concise', title: '简约型', desc: '语言精炼直达要点易理解' },
  { value: 'practical', title: '实用型', desc: '贴合项目实际贴近日常场景' },
];

const BOOL_OPTS = [
  { label: '无', value: '0' },
  { label: '有', value: '1' },
];

export type WriteParagraphSettingsSave = {
  nodeId: string;
  isLeaf: boolean;
  title: string;
  targetWords: number;
  meta: NodeWriteMeta;
  knowledgeMode: OutlineNodeKnowledgeMode;
  knowledgeIds: string[];
};

type Props = {
  open: boolean;
  projectId: string;
  node: OutlineNodePublic | null;
  isLeaf: boolean;
  initialMeta?: NodeWriteMeta | null;
  knowledgeOptions: KnowledgeItemPublic[];
  confirmLoading?: boolean;
  /** 默认「设置」；重编场景传「重编本段」/「生成本段」 */
  modalTitle?: string;
  /** 默认「保存」；重编场景传与 modalTitle 一致的确认文案 */
  okText?: string;
  onCancel: () => void;
  onSave: (payload: WriteParagraphSettingsSave) => void;
};

/**
 * Step4 段落设置弹窗（对齐小晓 paragraph-edit-dialog）。
 * 叶：完整字段；枝：标题+要求，其余批量落到子叶。
 */
export function WriteParagraphSettingsModal({
  open,
  projectId,
  node,
  isLeaf,
  initialMeta,
  knowledgeOptions,
  confirmLoading,
  modalTitle = '设置',
  okText = '保存',
  onCancel,
  onSave,
}: Props) {
  const { message } = App.useApp();
  const [title, setTitle] = useState('');
  const [targetWords, setTargetWords] = useState(1200);
  const [chart, setChart] = useState(false);
  const [table, setTable] = useState(false);
  const [image, setImage] = useState(false);
  const [paragraphMode, setParagraphMode] = useState<ParagraphMode>('plain');
  const [knowledgeMode, setKnowledgeMode] = useState<OutlineNodeKnowledgeMode>('inherit');
  const [knowledgeIds, setKnowledgeIds] = useState<string[]>([]);
  const [direction, setDirection] = useState('');
  const [directionOpen, setDirectionOpen] = useState(false);
  const [require, setRequire] = useState('');
  const [writingStyle, setWritingStyle] = useState<WritingStyle>('general');
  const [assistField, setAssistField] = useState<WriteAssistField | null>(null);

  useEffect(() => {
    if (!open || !node) return;
    const meta = { ...DEFAULT_NODE_WRITE_META, ...(initialMeta ?? {}) };
    setTitle(node.title || '');
    // 枝节点自身字数常为 0，优先用已有 meta 对应叶子或子叶字数作默认档
    let seedWords = node.target_words || 0;
    if (!isLeaf && node.children?.length) {
      const firstLeaf = (() => {
        const walk = (n: OutlineNodePublic): OutlineNodePublic | null => {
          if (!n.children?.length) return n;
          for (const c of n.children) {
            const hit = walk(c);
            if (hit) return hit;
          }
          return null;
        };
        return walk(node);
      })();
      if (firstLeaf?.target_words) seedWords = firstLeaf.target_words;
    }
    setTargetWords(snapSegmentWords(seedWords || 1200));
    setChart(meta.chart);
    setTable(meta.table);
    setImage(meta.image);
    setParagraphMode(meta.paragraph_mode);
    setKnowledgeIds(meta.knowledge_ids ?? []);
    setKnowledgeMode((meta.knowledge_ids?.length ? 'selected' : 'inherit') as OutlineNodeKnowledgeMode);
    setDirection(meta.direction ?? '');
    setDirectionOpen(Boolean((meta.direction ?? '').trim()));
    setRequire(meta.require ?? '');
    setWritingStyle(meta.writing_style);
    setAssistField(null);
    let cancelled = false;
    void (async () => {
      try {
        const policy = await fetchOutlineNodeKnowledgePolicy(projectId, node.id);
        if (cancelled) return;
        setKnowledgeMode(policy.mode);
        setKnowledgeIds(policy.knowledge_ids);
      } catch {
        /* 回退 meta.knowledge_ids */
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [open, node, isLeaf, initialMeta, projectId]);

  const kbOptions = useMemo(
    () => buildKnowledgeSelectOptionGroups(knowledgeOptions),
    [knowledgeOptions],
  );

  const runAssist = async (field: WriteAssistField) => {
    if (!node || !projectId || assistField) return;
    setAssistField(field);
    try {
      const current = field === 'direction' ? direction : require;
      const { text } = await writeAssist(projectId, {
        outline_node_id: node.id,
        field,
        hint: current.trim() || undefined,
      });
      if (field === 'direction') {
        setDirection(text.slice(0, 2000));
        setDirectionOpen(true);
      } else {
        setRequire(text.slice(0, 2000));
      }
    } catch (e) {
      message.error(e instanceof ApiError ? e.message : 'AI帮写失败');
    } finally {
      setAssistField(null);
    }
  };

  const handleOk = () => {
    if (!node) return;
    if (knowledgeMode === 'selected' && knowledgeIds.length === 0) {
      message.warning('指定资料模式至少选择一份');
      return;
    }
    const trimmed = title.trim() || node.title;
    const meta: NodeWriteMeta = {
      chart,
      table,
      image,
      paragraph_mode: paragraphMode,
      writing_style: writingStyle,
      direction: isLeaf ? direction.slice(0, 2000) : '',
      require: require.slice(0, 2000),
      knowledge_ids: knowledgeMode === 'selected' ? knowledgeIds : [],
    };
    onSave({
      nodeId: node.id,
      isLeaf,
      title: trimmed,
      targetWords,
      meta,
      knowledgeMode,
      knowledgeIds: knowledgeMode === 'selected' ? knowledgeIds : [],
    });
  };

  return (
    <Modal
      title={modalTitle}
      open={open}
      width={720}
      destroyOnHidden
      onCancel={onCancel}
      confirmLoading={confirmLoading}
      footer={[
        <Button key="cancel" onClick={onCancel}>
          取消
        </Button>,
        <Button key="ok" type="primary" loading={confirmLoading} onClick={handleOk}>
          {okText}
        </Button>,
      ]}
    >
      <div className={styles.form}>
        <div className={styles.field}>
          <span className={styles.label}>标题</span>
          <Input value={title} maxLength={200} onChange={(e) => setTitle(e.target.value)} />
        </div>

        {isLeaf ? (
          <>
            <div className={styles.field}>
              <span className={styles.label}>单段字数</span>
              <Select
                value={targetWords}
                options={SEGMENT_WORD_OPTIONS.map((n) => ({
                  value: n,
                  label: `${n}字`,
                }))}
                onChange={setTargetWords}
                style={{ width: 160 }}
              />
            </div>

            <div className={styles.field}>
              <span className={styles.label}>内容配置</span>
              <div className={styles.contentRow}>
                <ContentToggle label="图表" value={chart} onChange={setChart} />
                <ContentToggle label="表格" value={table} onChange={setTable} />
                <ContentToggle label="图片" value={image} onChange={setImage} vip />
              </div>
            </div>

            <div className={styles.field}>
              <span className={styles.label}>段落模式</span>
              <div className={styles.cardRow}>
                {PARAGRAPH_MODE_OPTS.map((opt) => (
                  <button
                    key={opt.value}
                    type="button"
                    className={`${styles.card} ${paragraphMode === opt.value ? styles.cardActive : ''}`}
                    onClick={() => setParagraphMode(opt.value)}
                  >
                    <span className={styles.cardTitle}>{opt.title}</span>
                    <span className={styles.cardDesc}>{opt.desc}</span>
                  </button>
                ))}
              </div>
            </div>

            <div className={styles.field}>
              <span className={styles.label}>知识策略</span>
              <Select
                value={knowledgeMode}
                options={[
                  { value: 'inherit', label: '继承项目' },
                  { value: 'selected', label: '指定资料' },
                  { value: 'none', label: '本章禁用' },
                ]}
                onChange={(m: OutlineNodeKnowledgeMode) => {
                  setKnowledgeMode(m);
                  if (m !== 'selected') setKnowledgeIds([]);
                }}
                style={{ width: 160 }}
              />
            </div>
            {knowledgeMode === 'selected' ? (
              <div className={styles.field}>
                <span className={styles.label}>选择知识库</span>
                <Select
                  mode="multiple"
                  allowClear
                  placeholder="从知识库中选择"
                  value={knowledgeIds}
                  options={kbOptions}
                  onChange={setKnowledgeIds}
                  optionFilterProp="label"
                />
              </div>
            ) : null}

            <div className={styles.field}>
              <div className={styles.fieldHead}>
                <span className={styles.label}>正文编写方向</span>
                <span className={styles.fieldHeadActions}>
                  <Button
                    type="link"
                    className={styles.collapseTrigger}
                    onClick={() => setDirectionOpen((v) => !v)}
                  >
                    {directionOpen ? '收起' : '展开'}
                  </Button>
                  <Button
                    type="link"
                    className={styles.collapseTrigger}
                    loading={assistField === 'direction'}
                    disabled={assistField !== null && assistField !== 'direction'}
                    onClick={() => void runAssist('direction')}
                  >
                    AI帮写
                  </Button>
                </span>
              </div>
              {directionOpen ? (
                <Input.TextArea
                  value={direction}
                  rows={3}
                  maxLength={2000}
                  placeholder="你可以输入编写方向，或稍后由 AI 帮写"
                  onChange={(e) => setDirection(e.target.value)}
                />
              ) : null}
            </div>

            <div className={styles.field}>
              <div className={styles.fieldHead}>
                <span className={styles.label}>正文编写要求</span>
                <Button
                  type="link"
                  className={styles.collapseTrigger}
                  loading={assistField === 'require'}
                  disabled={assistField !== null && assistField !== 'require'}
                  onClick={() => void runAssist('require')}
                >
                  AI帮写
                </Button>
              </div>
              <Input.TextArea
                value={require}
                rows={3}
                maxLength={2000}
                placeholder="对本段正文的具体要求"
                onChange={(e) => setRequire(e.target.value)}
              />
              <span className={styles.charCount}>{require.length}/2000</span>
            </div>

            <div className={styles.field}>
              <span className={styles.label}>正文写作风格</span>
              <div className={styles.cardRowStyle}>
                {STYLE_OPTS.map((opt) => (
                  <button
                    key={opt.value}
                    type="button"
                    className={`${styles.card} ${writingStyle === opt.value ? styles.cardActive : ''}`}
                    onClick={() => setWritingStyle(opt.value)}
                  >
                    <span className={styles.cardTitle}>{opt.title}</span>
                    <span className={styles.cardDesc}>{opt.desc}</span>
                  </button>
                ))}
              </div>
            </div>
          </>
        ) : (
          <>
            <div className={styles.field}>
              <span className={styles.label}>正文编写要求</span>
              <Input.TextArea
                value={require}
                rows={3}
                maxLength={2000}
                placeholder="对本枝子节点的统一编写要求"
                onChange={(e) => setRequire(e.target.value)}
              />
              <span className={styles.charCount}>{require.length}/2000</span>
            </div>

            <Divider style={{ margin: 0 }} />
            <p className={styles.batchHint}>以下设置将批量修改子节点</p>

            <div className={styles.field}>
              <span className={styles.label}>单段字数</span>
              <Select
                value={targetWords}
                options={SEGMENT_WORD_OPTIONS.map((n) => ({
                  value: n,
                  label: `${n}字`,
                }))}
                onChange={setTargetWords}
                style={{ width: 160 }}
              />
            </div>

            <div className={styles.field}>
              <span className={styles.label}>内容配置</span>
              <div className={styles.contentRow}>
                <ContentToggle label="图表" value={chart} onChange={setChart} />
                <ContentToggle label="表格" value={table} onChange={setTable} />
                <ContentToggle label="图片" value={image} onChange={setImage} vip />
              </div>
            </div>

            <div className={styles.field}>
              <span className={styles.label}>段落模式</span>
              <div className={styles.cardRow}>
                {PARAGRAPH_MODE_OPTS.map((opt) => (
                  <button
                    key={opt.value}
                    type="button"
                    className={`${styles.card} ${paragraphMode === opt.value ? styles.cardActive : ''}`}
                    onClick={() => setParagraphMode(opt.value)}
                  >
                    <span className={styles.cardTitle}>{opt.title}</span>
                    <span className={styles.cardDesc}>{opt.desc}</span>
                  </button>
                ))}
              </div>
            </div>

            <div className={styles.field}>
              <span className={styles.label}>知识策略</span>
              <Select
                value={knowledgeMode}
                options={[
                  { value: 'inherit', label: '继承项目' },
                  { value: 'selected', label: '指定资料' },
                  { value: 'none', label: '本章禁用' },
                ]}
                onChange={(m: OutlineNodeKnowledgeMode) => {
                  setKnowledgeMode(m);
                  if (m !== 'selected') setKnowledgeIds([]);
                }}
                style={{ width: 160 }}
              />
            </div>
            {knowledgeMode === 'selected' ? (
              <div className={styles.field}>
                <span className={styles.label}>选择知识库</span>
                <Select
                  mode="multiple"
                  allowClear
                  placeholder="从知识库中选择"
                  value={knowledgeIds}
                  options={kbOptions}
                  onChange={setKnowledgeIds}
                  optionFilterProp="label"
                />
              </div>
            ) : null}

            <div className={styles.field}>
              <span className={styles.label}>正文写作风格</span>
              <div className={styles.cardRowStyle}>
                {STYLE_OPTS.map((opt) => (
                  <button
                    key={opt.value}
                    type="button"
                    className={`${styles.card} ${writingStyle === opt.value ? styles.cardActive : ''}`}
                    onClick={() => setWritingStyle(opt.value)}
                  >
                    <span className={styles.cardTitle}>{opt.title}</span>
                    <span className={styles.cardDesc}>{opt.desc}</span>
                  </button>
                ))}
              </div>
            </div>
          </>
        )}
      </div>
    </Modal>
  );
}

function ContentToggle({
  label,
  value,
  onChange,
  vip,
}: {
  label: string;
  value: boolean;
  onChange: (v: boolean) => void;
  vip?: boolean;
}) {
  return (
    <div className={styles.contentItem}>
      <div className={styles.contentHead}>
        <span>{label}</span>
        {vip ? <span className={styles.vipTag}>专业旗舰专享</span> : null}
      </div>
      <Segmented
        size="small"
        options={BOOL_OPTS}
        value={value ? '1' : '0'}
        onChange={(v) => onChange(v === '1')}
      />
    </div>
  );
}
