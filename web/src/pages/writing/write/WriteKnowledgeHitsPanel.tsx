import { Button, Empty, List } from 'antd';
import { Link } from 'react-router-dom';
import type { KnowledgeHitRef } from '../../../api/generated/models/knowledgeHitRef';
import styles from './WritePage.module.css';

export function WriteKnowledgeHitsPanel({
  hits,
  onClose,
}: {
  hits: KnowledgeHitRef[];
  onClose: () => void;
}) {
  return (
    <aside className={styles.knowledgeSide} aria-label="知识库引用">
      <div className={styles.sidePanelTitle}>
        <span className={styles.sidePanelTitleBar} />
        <span className={styles.sidePanelTitleText}>知识库</span>
      </div>
      <div className={styles.sidePanelBody}>
        {hits.length === 0 ? (
          <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无知识库引用" />
        ) : (
          <List
            size="small"
            dataSource={hits}
            renderItem={(item) => (
              <List.Item className={styles.knowledgeHitItem}>
                <Link to={`/assets/knowledge`} className={styles.knowledgeHitLink}>
                  {item.title}
                </Link>
              </List.Item>
            )}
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
