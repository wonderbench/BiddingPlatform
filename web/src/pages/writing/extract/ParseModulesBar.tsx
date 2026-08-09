import type { ParseModuleState } from './parsePreview';
import { orderedParseModules, type ParsePreview } from './parsePreview';
import styles from './parseModulesBar.module.css';

const STATUS_TEXT: Record<string, string> = {
  pending: '待提取',
  running: '正在提取……',
  done: '已提取',
  empty: '未抽到',
  absent: '原文未发现',
  failed: '抽取失败',
};

function statusClass(status: string): string {
  if (status === 'done') return styles.done;
  if (status === 'running') return styles.running;
  if (status === 'absent' || status === 'empty') return styles.absent;
  if (status === 'failed') return styles.failed;
  return styles.pending;
}

function mark(status: string): string {
  if (status === 'done') return '✓';
  if (status === 'running') return '◌';
  if (status === 'failed') return '!';
  if (status === 'absent' || status === 'empty') return '—';
  return '·';
}

function detail(state: ParseModuleState): string {
  if (state.status === 'running') return STATUS_TEXT.running;
  if (state.note) return state.note;
  if (state.status === 'done' && typeof state.count === 'number' && state.count > 0) {
    return `已提取 ${state.count} 项`;
  }
  return STATUS_TEXT[state.status] || state.status;
}

export function ParseModulesBar({
  preview,
  recognizing,
}: {
  preview: ParsePreview | null;
  recognizing: boolean;
}) {
  // 仅在解析进行中展示；终态由正式 parse-result 面板承接
  if (!recognizing) return null;
  const rows = orderedParseModules(preview);
  if (!rows.length) {
    return <div className={styles.bar}>解析中…</div>;
  }
  const prog = preview?.progress;
  return (
    <div className={styles.bar}>
      {prog ? (
        <div className={styles.head}>
          解析中 · 已完成 {prog.done}/{prog.total}
        </div>
      ) : null}
      <ul className={styles.list}>
        {rows.map(({ key, state }) => (
          <li key={key} className={`${styles.row} ${statusClass(state.status)}`}>
            <span className={styles.mark}>{mark(state.status)}</span>
            <span className={styles.label}>{state.label || key}</span>
            <span className={styles.detail}>{detail(state)}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}
