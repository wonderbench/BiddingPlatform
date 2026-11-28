import { UploadOutlined } from '@ant-design/icons';
import { App, Button, Input, Modal, Select, Space, Table, Tag, Upload } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import { useState } from 'react';
import {
  importProposalMarkdown,
  previewProposalMapping,
  type ProposalPreview,
} from '../../../api/client';
import styles from './ImportProposal.module.css';
import {
  buildApplyItems,
  buildProposalRows,
  confidenceText,
  duplicateSectionIndexes,
  needsConflictChoice,
  type ProposalRow,
} from './proposalRows';

type ImportProposalButtonProps = {
  projectId: string;
  disabled?: boolean;
  onImported: () => void;
};

const STATUS_TAG: Record<string, { color: string; text: string }> = {
  matched: { color: 'success', text: '已匹配' },
  conflict: { color: 'warning', text: '内容冲突' },
  unmatched_leaf: { color: 'default', text: '无来源' },
};

/** 已有方案扩写：上传 → 映射预览（可改来源、选冲突策略）→ 确认写入并锁定原文。 */
export function ImportProposalButton({
  projectId,
  disabled,
  onImported,
}: ImportProposalButtonProps) {
  const { message } = App.useApp();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [text, setText] = useState('');
  const [preview, setPreview] = useState<ProposalPreview | null>(null);
  const [rows, setRows] = useState<ProposalRow[]>([]);

  const close = () => {
    setOpen(false);
    setPreview(null);
    setRows([]);
  };

  const runPreview = async () => {
    if (!text.trim()) {
      message.warning('请粘贴或上传已有方案 Markdown');
      return;
    }
    setBusy(true);
    try {
      const result = await previewProposalMapping(projectId, text);
      setPreview(result);
      setRows(buildProposalRows(result));
    } catch (err) {
      message.error(err instanceof Error ? err.message : '解析失败');
    } finally {
      setBusy(false);
    }
  };

  const runApply = async () => {
    const dup = duplicateSectionIndexes(rows);
    if (dup.size) {
      message.warning('同一来源章节只能对应一个目录叶子，请调整标红的行');
      return;
    }
    setBusy(true);
    try {
      const result = await importProposalMarkdown(projectId, text, buildApplyItems(rows));
      const parts = [`已写入并锁定 ${result.matched} 节原文`];
      if (result.skipped_conflicts?.length) {
        parts.push(`保留原内容 ${result.skipped_conflicts.length} 节`);
      }
      if (result.pending_added) parts.push(`${result.pending_added} 节进入待处理区`);
      message.success(parts.join('；'));
      close();
      setText('');
      onImported();
    } catch (err) {
      message.error(err instanceof Error ? err.message : '导入失败，请重新预览后重试');
    } finally {
      setBusy(false);
    }
  };

  const sectionOptions = (preview?.sections ?? [])
    .filter((s) => s.body_chars > 0)
    .map((s) => ({ value: s.index, label: s.title }));
  const dupSections = duplicateSectionIndexes(rows);

  const updateRow = (id: string, patch: Partial<ProposalRow>) =>
    setRows((prev) =>
      prev.map((r) => (r.leaf.outline_node_id === id ? { ...r, ...patch } : r)),
    );

  const columns: ColumnsType<ProposalRow> = [
    { title: '目录叶子', dataIndex: ['leaf', 'title'], ellipsis: true, width: 180 },
    {
      title: '状态',
      width: 96,
      render: (_, r) => {
        const tag = STATUS_TAG[r.leaf.status] ?? STATUS_TAG.unmatched_leaf;
        return <Tag color={tag.color}>{tag.text}</Tag>;
      },
    },
    {
      title: '来源章节',
      render: (_, r) => (
        <Select
          size="small"
          allowClear
          showSearch
          optionFilterProp="label"
          placeholder="不导入"
          value={r.sectionIndex ?? undefined}
          options={sectionOptions}
          status={r.sectionIndex !== null && dupSections.has(r.sectionIndex) ? 'error' : undefined}
          className={styles.fullWidth}
          onChange={(v) => updateRow(r.leaf.outline_node_id, { sectionIndex: v ?? null })}
        />
      ),
    },
    {
      title: '置信度',
      width: 72,
      render: (_, r) =>
        r.sectionIndex !== null && r.sectionIndex === r.leaf.section_index
          ? confidenceText(r.leaf.confidence)
          : r.sectionIndex === null
            ? '—'
            : '手动',
    },
    {
      title: '已有内容',
      width: 150,
      render: (_, r) =>
        needsConflictChoice(r) ? (
          <Select
            size="small"
            value={r.onConflict}
            className={styles.fullWidth}
            options={[
              { value: 'keep', label: '保留原内容' },
              { value: 'overwrite', label: '用原文覆盖' },
            ]}
            onChange={(v) => updateRow(r.leaf.outline_node_id, { onConflict: v })}
          />
        ) : (
          <span className={styles.muted}>{(r.leaf.existing_chars ?? 0) > 0 ? '相同' : '空白'}</span>
        ),
    },
  ];

  const unmatchedSections = preview?.unmatched_sections ?? [];

  return (
    <>
      <Button icon={<UploadOutlined />} disabled={disabled} onClick={() => setOpen(true)}>
        导入成稿
      </Button>
      <Modal
        title="导入已有方案"
        open={open}
        onCancel={close}
        width={preview ? 920 : 520}
        destroyOnHidden
        footer={
          preview ? (
            <Space>
              <Button onClick={() => setPreview(null)} disabled={busy}>
                返回修改
              </Button>
              <Button type="primary" loading={busy} onClick={() => void runApply()}>
                确认导入
              </Button>
            </Space>
          ) : (
            <Space>
              <Button onClick={close}>取消</Button>
              <Button type="primary" loading={busy} onClick={() => void runPreview()}>
                预览映射
              </Button>
            </Space>
          )
        }
      >
        {preview ? (
          <>
            <p className={styles.hint}>
              确认后匹配章节写入并标记「原文」，之后「AI 写作」只会填充空白章节。
              {unmatchedSections.length > 0
                ? `未对应目录的 ${unmatchedSections.length} 节（${unmatchedSections
                    .slice(0, 5)
                    .map((s) => s.title)
                    .join('、')}${unmatchedSections.length > 5 ? '…' : ''}）将进入待处理区。`
                : ''}
            </p>
            <Table<ProposalRow>
              size="small"
              rowKey={(r) => r.leaf.outline_node_id}
              columns={columns}
              dataSource={rows}
              pagination={false}
              scroll={{ y: 380 }}
            />
          </>
        ) : (
          <>
            <p className={styles.hint}>
              按标题匹配目录叶子（忽略编号与标点，允许近似标题），预览确认后才写入。
            </p>
            <Upload
              accept=".md,.markdown,.txt"
              showUploadList={false}
              beforeUpload={(file) => {
                void file.text().then((raw) => {
                  setText(raw);
                  message.success(file.name);
                });
                return Upload.LIST_IGNORE;
              }}
            >
              <Button size="small">选择 Markdown</Button>
            </Upload>
            <Input.TextArea
              value={text}
              onChange={(e) => setText(e.target.value)}
              rows={10}
              className={styles.textarea}
            />
          </>
        )}
      </Modal>
    </>
  );
}
