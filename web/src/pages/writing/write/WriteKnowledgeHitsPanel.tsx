import { Button, Empty, List } from 'antd';
import { Link } from 'react-router-dom';
import type { KnowledgeHitRef } from '../../../api/generated/models/knowledgeHitRef';
import type { KnowledgeItemPublic } from '../../../api/client';
import styles from './WritePage.module.css';

export function WriteKnowledgeHitsPanel({
  hits,
  knowledgeOptions,
  onClose,
}: {
  hits: KnowledgeHitRef[];
  knowledgeOptions: KnowledgeItemPublic[];
  onClose: () => void;
}) {
  const byId = new Map(knowledgeOptions.map((k) => [k.id, k]));

  return (
    <aside className={styles.knowledgeSide} aria-label="知识库引用">
      <div className={styles.sidePanelTitle}>
        <span className={styles.sidePanelTitleBar} />
        <span className={styles.sidePanelTitleText}>知识库</span>
      </div>
      <p className={styles.knowledgeSideHint}>最近一次生成本段时命中的资料（与下方「引用知识库」多选分工）</p>
      <div className={styles.sidePanelBody}>
        {hits.length === 0 ? (
          <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无知识库引用" />
        ) : (
          <List
            size="small"
            dataSource={hits}
            renderItem={(item) => {
              const full = byId.get(item.id);
              const summary = (full?.summary || '').trim();
              return (
                <List.Item className={styles.knowledgeHitItem}>
                  <div className={styles.knowledgeHitBlock}>
                    <Link
                      to={`/assets/knowledge?preview=${encodeURIComponent(item.id)}`}
                      className={styles.knowledgeHitLink}
                    >
                      {item.title}
                    </Link>
                    {summary ? (
                      <div className={styles.knowledgeHitSummary}>{summary}</div>
                    ) : (
                      <div className={styles.knowledgeHitSummaryMuted}>无摘要，点击标题预览全文</div>
                    )}
                  </div>
                </List.Item>
              );
            }}
          />
        )}
      </div>
      <div className={styles.sidePanelFooter}>
        <Button size="small" onClick={onClose}>
          关闭
        </Button>
      </div>
    </aside>
  );
}
