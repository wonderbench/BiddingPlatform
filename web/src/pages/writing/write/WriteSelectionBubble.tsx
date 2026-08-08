import { Button, Spin } from 'antd';
import {
  ArrowDownOutlined,
  ArrowUpOutlined,
  DeleteOutlined,
} from '@ant-design/icons';
import styles from './WritePage.module.css';

export type WriteSelectionBubbleAction =
  | 'up'
  | 'down'
  | 'expand'
  | 'shrink'
  | 'rewrite'
  | 'summarize_table'
  | 'summarize_image'
  | 'delete';

const AI_ACTIONS: { key: WriteSelectionBubbleAction; label: string }[] = [
  { key: 'expand', label: '扩写' },
  { key: 'shrink', label: '缩写' },
  { key: 'rewrite', label: '改写' },
  { key: 'summarize_image', label: '总结图' },
  { key: 'summarize_table', label: '总结表' },
];

/** 选区浮条（对齐小晓紧凑横条） */
export function WriteSelectionBubble({
  visible,
  anchorRect,
  loading,
  onAction,
  onClose,
}: {
  visible: boolean;
  anchorRect: DOMRect | null;
  loading?: boolean;
  onAction: (action: WriteSelectionBubbleAction) => void;
  onClose: () => void;
}) {
  if (!visible || !anchorRect) return null;

  const top = Math.max(8, anchorRect.top - 36);
  const left = anchorRect.left + anchorRect.width / 2;

  return (
    <div
      className={styles.selectionBubble}
      style={{ top, left }}
      role="toolbar"
      aria-label="选区操作"
      onMouseDown={(e) => e.preventDefault()}
    >
      {loading ? <Spin size="small" className={styles.selectionBubbleSpin} /> : null}
      <Button
        type="text"
        size="small"
        className={styles.selectionBubbleBtn}
        icon={<ArrowUpOutlined />}
        disabled={loading}
        onClick={() => onAction('up')}
      >
        上
      </Button>
      <Button
        type="text"
        size="small"
        className={styles.selectionBubbleBtn}
        icon={<ArrowDownOutlined />}
        disabled={loading}
        onClick={() => onAction('down')}
      >
        下
      </Button>
      <span className={styles.selectionBubbleSep} aria-hidden />
      {AI_ACTIONS.map(({ key, label }) => (
        <Button
          key={key}
          type="text"
          size="small"
          className={styles.selectionBubbleBtn}
          disabled={loading}
          onClick={() => onAction(key)}
        >
          {label}
        </Button>
      ))}
      <span className={styles.selectionBubbleSep} aria-hidden />
      <Button
        type="text"
        size="small"
        danger
        className={styles.selectionBubbleBtn}
        icon={<DeleteOutlined />}
        disabled={loading}
        onClick={() => onAction('delete')}
      >
        删除
      </Button>
      <Button
        type="text"
        size="small"
        className={styles.selectionBubbleBtnMuted}
        disabled={loading}
        onClick={onClose}
        aria-label="关闭"
      >
        ×
      </Button>
    </div>
  );
}
