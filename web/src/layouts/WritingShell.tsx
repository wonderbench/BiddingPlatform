import { Steps } from 'antd';
import type { ReactNode } from 'react';
import { useNavigate } from 'react-router-dom';
import { ProjectFactsButton } from '../pages/writing/ProjectFactsButton';
import { RollbackHistoryButton } from '../pages/writing/RollbackHistoryButton';
import styles from './WritingShell.module.css';

export type WritingStep = 'extract' | 'plan' | 'outline' | 'write';

const STEPS: { key: WritingStep; title: string }[] = [
  { key: 'extract', title: '提取基础信息' },
  { key: 'plan', title: '生成项目规划' },
  { key: 'outline', title: '生成方案目录' },
  { key: 'write', title: '生成方案正文' },
];

const STEP_ORDER: WritingStep[] = ['extract', 'plan', 'outline', 'write'];

interface WritingShellProps {
  step: WritingStep;
  bidId?: string;
  reached?: WritingStep;
  /** 无 bid 时（入口页）步骤全部未完成样式 */
  entryMode?: boolean;
  /** 创建方案等场景隐藏顶部步骤条 */
  hideHeader?: boolean;
  footer?: ReactNode;
  children: ReactNode;
}

export function WritingShell({
  step,
  bidId,
  reached = step,
  entryMode = false,
  hideHeader = false,
  footer,
  children,
}: WritingShellProps) {
  const navigate = useNavigate();
  const current = STEP_ORDER.indexOf(step);
  const reachedIdx = entryMode ? -1 : STEP_ORDER.indexOf(reached);

  return (
    <div className="writing-shell">
      {hideHeader ? null : (
        <header className={`writing-header ${styles.header}`}>
          <div className="writing-steps">
            <Steps
              size="small"
              current={entryMode ? -1 : current}
              items={STEPS.map((s, i) => ({
                title: s.title,
                status: entryMode
                  ? 'wait'
                  : i < current
                    ? 'finish'
                    : i === current
                      ? 'process'
                      : 'wait',
                disabled: entryMode || i > reachedIdx,
                onClick: () => {
                  if (!entryMode && bidId && i <= reachedIdx) {
                    navigate(`/bids/${bidId}/${s.key}`);
                  }
                },
                style:
                  !entryMode && bidId && i <= reachedIdx
                    ? { cursor: 'pointer' }
                    : undefined,
              }))}
            />
          </div>
          {!entryMode && bidId ? (
            <div className={styles.headerExtra}>
              <ProjectFactsButton projectId={bidId} />
              <RollbackHistoryButton projectId={bidId} />
            </div>
          ) : null}
        </header>
      )}

      <main className="writing-main">{children}</main>

      {footer ? <footer className="writing-footer">{footer}</footer> : null}
    </div>
  );
}

export function WritingFooterBar({
  left,
  center,
  right,
}: {
  left?: ReactNode;
  center?: ReactNode;
  right?: ReactNode;
}) {
  return (
    <div className="writing-footer-inner">
      <div className="writing-footer-left">{left}</div>
      <div className="writing-footer-center">{center}</div>
      <div className="writing-footer-right">{right}</div>
    </div>
  );
}

export function SectionBar({ title, extra }: { title: string; extra?: ReactNode }) {
  return (
    <div className="wc-section-bar">
      <div className="wc-section-title">
        <span className="wc-section-mark" />
        {title}
      </div>
      {extra}
    </div>
  );
}
