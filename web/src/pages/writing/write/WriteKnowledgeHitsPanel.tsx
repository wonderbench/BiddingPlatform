import { Alert, Button, Drawer, Empty, List, Spin, Tag } from 'antd';
import { useEffect, useState } from 'react';
import {
  ApiError,
  getKnowledgeContent,
  listChapterKnowledgeEvidence,
  type KnowledgeEvidencePublic,
  type KnowledgeItemPublic,
} from '../../../api/client';
import { PlanMarkdownPreview } from '../../../components/PlanMarkdownPreview';
import styles from './WritePage.module.css';

const MODE_LABEL: Record<string, string> = {
  project_selected: '项目指定',
  node_selected: '章节指定',
  auto: '自动召回',
  none: '未使用',
  legacy_unverifiable: '历史命中',
};

function formatTime(iso: string | undefined): string {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString('zh-CN', { hour12: false });
}

export function WriteKnowledgeHitsPanel({
  projectId,
  chapterId,
  chapterVersion,
  knowledgeOptions,
  onClose,
}: {
  projectId: string;
  chapterId: string;
  chapterVersion?: number;
  knowledgeOptions: KnowledgeItemPublic[];
  onClose: () => void;
}) {
  const [items, setItems] = useState<KnowledgeEvidencePublic[]>([]);
  const [unusedReason, setUnusedReason] = useState<string | null>(null);
  // 已完成请求的键与结果；键与当前不一致即视为加载中（派生，避免在 effect 内同步 setState）
  const [settled, setSettled] = useState<{ key: string; error: boolean } | null>(null);
  const requestKey = `${projectId}|${chapterId}|${chapterVersion ?? ''}`;
  const loading = settled?.key !== requestKey;
  const loadError = settled?.key === requestKey && settled.error;
  const [previewOpen, setPreviewOpen] = useState(false);
  const [previewTitle, setPreviewTitle] = useState('');
  const [previewContent, setPreviewContent] = useState('');
  const [previewLoading, setPreviewLoading] = useState(false);

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      let failed = false;
      try {
        const data = await listChapterKnowledgeEvidence(projectId, chapterId);
        if (cancelled) return;
        setItems(data.items ?? []);
        setUnusedReason(data.unused_reason ?? null);
      } catch {
        if (cancelled) return;
        setItems([]);
        setUnusedReason(null);
        failed = true;
      } finally {
        if (!cancelled) setSettled({ key: requestKey, error: failed });
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [projectId, chapterId, chapterVersion, requestKey]);

  const openPreview = async (row: KnowledgeEvidencePublic) => {
    setPreviewTitle(row.knowledge_title_snapshot);
    setPreviewOpen(true);
    setPreviewContent('');
    if (!row.knowledge_item_id) {
      setPreviewContent(row.excerpt_text || '（资料已删除，仅保留摘录快照）');
      return;
    }
    setPreviewLoading(true);
    try {
      const data = await getKnowledgeContent(row.knowledge_item_id);
      setPreviewContent(data.content || row.excerpt_text || '');
      if (data.title) setPreviewTitle(data.title);
    } catch (err) {
      const msg =
        err instanceof ApiError ? err.message : '预览加载失败，已显示注入摘录';
      setPreviewContent(`${msg}\n\n---\n\n${row.excerpt_text || ''}`);
    } finally {
      setPreviewLoading(false);
    }
  };

  const categoryById = new Map(knowledgeOptions.map((k) => [k.id, k.category]));

  return (
    <aside className={styles.knowledgeSide} aria-label="本次生成知识依据">
      <div className={styles.sidePanelTitle}>
        <span className={styles.sidePanelTitleBar} />
        <span className={styles.sidePanelTitleText}>本次生成知识依据</span>
      </div>
      <p className={styles.knowledgeSideHint}>
        最近一次生成本段时实际注入 Prompt 的资料片段（非正文已引用证明）
      </p>
      <div className={styles.sidePanelBody}>
        {loading ? (
          <div className={styles.knowledgePanelLoading}>
            <Spin size="small" />
          </div>
        ) : loadError ? (
          <Alert
            type="warning"
            showIcon
            message="知识依据暂不可用"
            description="不影响正文编辑与保存，稍后可重开本面板。"
          />
        ) : items.length === 0 ? (
          <Empty
            image={Empty.PRESENTED_IMAGE_SIMPLE}
            description={
              unusedReason
                ? `本次未注入资料（${unusedReason}）`
                : '暂无已注入资料'
            }
          />
        ) : (
          <List
            size="small"
            dataSource={items}
            renderItem={(item) => {
              const cat = item.knowledge_item_id
                ? categoryById.get(item.knowledge_item_id)
                : undefined;
              return (
                <List.Item className={styles.knowledgeHitItem}>
                  <div className={styles.knowledgeHitBlock}>
                    <div className={styles.knowledgeHitMeta}>
                      <Tag bordered={false}>
                        {MODE_LABEL[item.retrieval_mode] || item.retrieval_mode}
                      </Tag>
                      {item.stale ? (
                        <Tag color="warning" bordered={false}>
                          资料已更新
                        </Tag>
                      ) : null}
                      {cat ? (
                        <Tag bordered={false} className={styles.knowledgeHitCat}>
                          {cat}
                        </Tag>
                      ) : null}
                    </div>
                    <button
                      type="button"
                      className={styles.knowledgeHitLinkBtn}
                      onClick={() => void openPreview(item)}
                    >
                      {item.knowledge_title_snapshot}
                    </button>
                    {item.heading_path ? (
                      <div className={styles.knowledgeHitHeading}>{item.heading_path}</div>
                    ) : null}
                    {item.excerpt_text ? (
                      <div className={styles.knowledgeHitSummary}>{item.excerpt_text}</div>
                    ) : (
                      <div className={styles.knowledgeHitSummaryMuted}>无摘录快照</div>
                    )}
                    <div className={styles.knowledgeHitFooter}>
                      v{item.chapter_version}
                      {item.created_at ? ` · ${formatTime(item.created_at)}` : ''}
                    </div>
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

      <Drawer
        title={previewTitle || '资料预览'}
        width={720}
        open={previewOpen}
        onClose={() => setPreviewOpen(false)}
        destroyOnClose
        // 写作页内预览，不离开未保存正文
        getContainer={false}
        rootStyle={{ position: 'absolute' }}
      >
        {previewLoading ? (
          <Spin />
        ) : (
          <PlanMarkdownPreview content={previewContent} />
        )}
      </Drawer>
    </aside>
  );
}
