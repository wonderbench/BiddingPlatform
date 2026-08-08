import { Button, Divider, Input, Modal, Select, Segmented } from 'antd';
import { useEffect, useMemo, useState } from 'react';
import type { KnowledgeItemPublic, OutlineNodePublic } from '../../../api/client';
import {
  DEFAULT_NODE_WRITE_META,
  SEGMENT_WORD_OPTIONS,
  snapSegmentWords,
  type NodeWriteMeta,
  type ParagraphMode,
  type WritingStyle,
} from './writeMeta';
import styles from './WriteParagraphSettingsModal.module.css';

const PARAGRAPH_MODE_OPTS: {
  value: ParagraphMode;
  title: string;
  desc: string;
}[] = [
  { value: 'plain', title: '常规分段', desc: '按自然段落组织正文内容' },
  { value: 'titled', title: '标题分段', desc: '以小标题划分内容层次' },
  { value: 'composite', title: '复合分段', desc: '标题与段落组合编排' },
];

const STYLE_OPTS: {
  value: WritingStyle;
  title: string;
  desc: string;
}[] = [
  { value: 'general', title: '通用型', desc: '规范均衡' },
  { value: 'data', title: '数据型', desc: '量化论证' },
  { value: 'concise', title: '简约型', desc: '精简表达' },
  { value: 'practical', title: '实用型', desc: '落地可操作' },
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
};

type Props = {
  open: boolean;
  node: OutlineNodePublic | null;
  isLeaf: boolean;
  initialMeta?: NodeWriteMeta | null;
  knowledgeOptions: KnowledgeItemPublic[];
  confirmLoading?: boolean;
  onCancel: () => void;
  onSave: (payload: WriteParagraphSettingsSave) => void;
};

/**
 * Step4 段落设置弹窗（对齐小晓 paragraph-edit-dialog）。
 * 叶：完整字段；枝：标题+要求，其余批量落到子叶。
 */
export function WriteParagraphSettingsModal({
  open,
  node,
  isLeaf,
  initialMeta,
  knowledgeOptions,
  confirmLoading,
  onCancel,
  onSave,
}: Props) {
  const [title, setTitle] = useState('');
  const [targetWords, setTargetWords] = useState(1200);
  const [chart, setChart] = useState(false);
  const [table, setTable] = useState(false);
  const [image, setImage] = useState(false);
  const [paragraphMode, setParagraphMode] = useState<ParagraphMode>('plain');
  const [knowledgeIds, setKnowledgeIds] = useState<string[]>([]);
  const [direction, setDirection] = useState('');
  const [directionOpen, setDirectionOpen] = useState(false);
  const [require, setRequire] = useState('');
  const [writingStyle, setWritingStyle] = useState<WritingStyle>('general');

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
    setDirection(meta.direction ?? '');
    setDirectionOpen(Boolean((meta.direction ?? '').trim()));
    setRequire(meta.require ?? '');
    setWritingStyle(meta.writing_style);
  }, [open, node, isLeaf, initialMeta]);

  const kbOptions = useMemo(
    () =>
      knowledgeOptions.map((k) => ({
        value: k.id,
        label: k.title,
      })),
    [knowledgeOptions],
  );

  const handleOk = () => {
    if (!node) return;
    const trimmed = title.trim() || node.title;
    const meta: NodeWriteMeta = {
      chart,
      table,
      image,
      paragraph_mode: paragraphMode,
      writing_style: writingStyle,
      direction: isLeaf ? direction.slice(0, 2000) : '',
      require: require.slice(0, 2000),
      knowledge_ids: knowledgeIds,
    };
    onSave({
      nodeId: node.id,
      isLeaf,
      title: trimmed,
      targetWords,
      meta,
    });
  };

  return (
    <Modal
      title={isLeaf ? '段落设置' : '枝节点设置'}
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
          保存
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
                options={SEGMENT_WORD_OPTIONS.map((n) => ({ value: n, label: String(n) }))}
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
              <span className={styles.label}>选择知识库</span>
              <Select
                mode="multiple"
                allowClear
                placeholder="可选知识条目"
                value={knowledgeIds}
                options={kbOptions}
                onChange={setKnowledgeIds}
                optionFilterProp="label"
              />
            </div>

            <div className={styles.field}>
              <div className={styles.fieldHead}>
                <span className={styles.label}>正文编写方向</span>
                <Button
                  type="link"
                  className={styles.collapseTrigger}
                  onClick={() => setDirectionOpen((v) => !v)}
                >
                  {directionOpen ? '收起' : '展开'}
                </Button>
              </div>
              {directionOpen ? (
                <Input.TextArea
                  value={direction}
                  rows={3}
                  maxLength={2000}
                  placeholder="可选，补充本章/本段编写方向"
                  onChange={(e) => setDirection(e.target.value)}
                />
              ) : null}
            </div>

            <div className={styles.field}>
              <span className={styles.label}>正文编写要求</span>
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
                options={SEGMENT_WORD_OPTIONS.map((n) => ({ value: n, label: String(n) }))}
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
              <span className={styles.label}>选择知识库</span>
              <Select
                mode="multiple"
                allowClear
                placeholder="可选知识条目"
                value={knowledgeIds}
                options={kbOptions}
                onChange={setKnowledgeIds}
                optionFilterProp="label"
              />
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
