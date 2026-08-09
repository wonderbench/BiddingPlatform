import { Tag } from 'antd';
import { STAGE_LABEL, type BidStage } from '../data/mock';

const stageColor: Record<BidStage, string> = {
  extract: 'processing',
  plan: 'cyan',
  outline: 'geekblue',
  write: 'blue',
  export: 'success',
};

export function StageTag({ stage }: { stage: BidStage }) {
  return <Tag color={stageColor[stage]}>{STAGE_LABEL[stage]}</Tag>;
}

export function ParseStatusTag({
  status,
}: {
  status: 'queued' | 'parsing' | 'success' | 'partial' | 'failed' | 'manual';
}) {
  const map = {
    queued: { color: 'default', text: '排队中' },
    parsing: { color: 'processing', text: '解析中' },
    success: { color: 'success', text: '解析成功' },
    partial: { color: 'warning', text: '部分成功' },
    failed: { color: 'error', text: '解析失败' },
    manual: { color: 'blue', text: '手动补录' },
  } as const;
  const item = map[status];
  return <Tag color={item.color}>{item.text}</Tag>;
}

export function KnowledgeStatusTag({ status }: { status: string }) {
  const map: Record<string, { color: string; text: string }> = {
    ready: { color: 'success', text: '就绪' },
    parsing: { color: 'processing', text: '解析中' },
    processing: { color: 'processing', text: '解析中' },
    failed: { color: 'error', text: '失败' },
    uploading: { color: 'blue', text: '上传中' },
  };
  const item = map[status] ?? { color: 'default', text: status || '未知' };
  return <Tag color={item.color}>{item.text}</Tag>;
}

export function KnowledgeEnrichStatusTag({ status }: { status: string }) {
  const map: Record<string, { color: string; text: string }> = {
    pending: { color: 'default', text: '待摘要' },
    enriching: { color: 'processing', text: '摘要生成中' },
    ready: { color: 'success', text: '摘要就绪' },
    failed: { color: 'warning', text: '摘要失败' },
  };
  const item = map[status] ?? { color: 'default', text: status || '未知' };
  return <Tag color={item.color}>{item.text}</Tag>;
}

export function ChapterStatusDot({
  status,
}: {
  status: 'empty' | 'queued' | 'writing' | 'done' | 'failed' | 'editing';
}) {
  const color = {
    empty: 'var(--color-text-quaternary)',
    queued: 'var(--color-brand-soft)',
    writing: 'var(--color-brand-primary)',
    done: 'var(--color-success)',
    failed: 'var(--color-danger)',
    editing: '#00c0db',
  }[status];
  return (
    <span
      style={{
        width: 8,
        height: 8,
        borderRadius: '50%',
        background: color,
        display: 'inline-block',
        flexShrink: 0,
      }}
    />
  );
}
