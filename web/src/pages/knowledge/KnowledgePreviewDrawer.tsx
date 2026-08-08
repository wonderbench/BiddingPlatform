import { FullscreenExitOutlined, FullscreenOutlined } from '@ant-design/icons';
import { Button, Drawer } from 'antd';
import { useEffect, useMemo, useRef, useState } from 'react';
import { PlanMarkdownPreview } from '../../components/PlanMarkdownPreview';
import { extractPlanOutline } from '../../utils/planOutline';
import styles from './KnowledgePreviewDrawer.module.css';

type Props = {
  open: boolean;
  title: string;
  content: string;
  loading: boolean;
  onClose: () => void;
};

export function KnowledgePreviewDrawer({ open, title, content, loading, onClose }: Props) {
  const [fullscreen, setFullscreen] = useState(false);
  const contentRef = useRef<HTMLDivElement>(null);
  const outline = useMemo(() => extractPlanOutline(content), [content]);

  useEffect(() => {
    if (!open) setFullscreen(false);
  }, [open]);

  const jumpToOutline = (index: number) => {
    contentRef.current
      ?.querySelector(`#plan-outline-${index}`)
      ?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  };

  const body = loading ? (
    <span className={styles.loading}>加载中…</span>
  ) : fullscreen ? (
    <div className={styles.fullscreenLayout}>
      <aside className={styles.toc}>
        <div className={styles.tocTitle}>目录</div>
        {outline.length ? (
          <ul className={styles.tocList}>
            {outline.map((item, index) => {
              const levelClass =
                item.level === 1
                  ? styles.level1
                  : item.level === 2
                    ? styles.level2
                    : styles.level3;
              return (
                <li key={`${item.level}-${index}-${item.title}`}>
                  <button
                    type="button"
                    className={`${styles.tocItem} ${levelClass}`}
                    title={item.title}
                    onClick={() => jumpToOutline(index)}
                  >
                    {item.title}
                  </button>
                </li>
              );
            })}
          </ul>
        ) : (
          <div className={styles.tocEmpty}>暂无标题目录</div>
        )}
      </aside>
      <div className={styles.content} ref={contentRef}>
        <PlanMarkdownPreview content={content} />
      </div>
    </div>
  ) : (
    <div ref={contentRef}>
      <PlanMarkdownPreview content={content} />
    </div>
  );

  return (
    <Drawer
      title={title || '预览'}
      width={fullscreen ? '100%' : 720}
      open={open}
      onClose={onClose}
      destroyOnClose
      extra={
        <Button
          type="text"
          icon={fullscreen ? <FullscreenExitOutlined /> : <FullscreenOutlined />}
          aria-label={fullscreen ? '退出全屏' : '全屏预览'}
          onClick={() => setFullscreen((v) => !v)}
        />
      }
      styles={
        fullscreen
          ? {
              body: {
                padding: 0,
                height: 'calc(100vh - 55px)',
                overflow: 'hidden',
              },
            }
          : undefined
      }
    >
      {body}
    </Drawer>
  );
}
