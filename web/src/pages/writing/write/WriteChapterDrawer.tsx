import { Button, Drawer, Input, Select, Space, Tag, message } from 'antd';
import { useEffect, useMemo, useState } from 'react';
import {
  ApiError,
  patchChapter,
  updateProject,
  type ChapterPublic,
  type KnowledgeItemPublic,
} from '../../../api/client';
import {
  responseLevelLabel,
  scanChapterScoreResponses,
  summarizeChapterResponses,
  type ScoreResponseLevel,
} from '../../../utils/scoreResponseScan';
import type { ScoreItem } from '../../../utils/scoreItems';
import { countContentChars } from '../../../utils/outlineTreeOps';
import styles from './WritePage.module.css';

function levelTagColor(level: ScoreResponseLevel): string {
  switch (level) {
    case 'covered':
      return 'success';
    case 'weak':
      return 'warning';
    case 'missing':
      return 'error';
    default:
      return 'default';
  }
}

export function WriteChapterDrawer({
  open,
  projectId,
  chapter,
  scoreItems,
  knowledgeIds,
  knowledgeOptions,
  writing,
  onClose,
  onSaved,
  onRewrite,
  onKnowledgeChange,
}: {
  open: boolean;
  projectId: string;
  chapter: ChapterPublic | null;
  scoreItems: ScoreItem[];
  knowledgeIds: string[];
  knowledgeOptions: KnowledgeItemPublic[];
  writing: boolean;
  onClose: () => void;
  onSaved: (chapter: ChapterPublic) => void;
  onRewrite: () => void;
  onKnowledgeChange: (ids: string[]) => void;
}) {
  const [content, setContent] = useState('');
  const [saving, setSaving] = useState(false);
  const [savingKb, setSavingKb] = useState(false);

  useEffect(() => {
    if (chapter) setContent(chapter.content_md);
  }, [chapter?.id, chapter?.content_md]);

  const hits = useMemo(
    () => scanChapterScoreResponses(content, scoreItems),
    [content, scoreItems],
  );
  const summary = useMemo(() => summarizeChapterResponses(hits), [hits]);

  const save = async () => {
    if (!projectId || !chapter) return;
    setSaving(true);
    try {
      const updated = await patchChapter(projectId, chapter.id, { content_md: content });
      onSaved(updated);
      message.success('已保存');
    } catch (e) {
      message.error(e instanceof ApiError ? e.message : '保存失败');
    } finally {
      setSaving(false);
    }
  };

  return (
    <Drawer
      title={chapter?.title ?? '正文'}
      width={560}
      open={open}
      onClose={onClose}
      destroyOnClose={false}
      extra={
        <Space>
          <Button onClick={() => void onRewrite()} disabled={!chapter || writing}>
            重写本段
          </Button>
          <Button type="primary" loading={saving} disabled={!chapter} onClick={() => void save()}>
            保存
          </Button>
        </Space>
      }
    >
      {!chapter ? (
        <span className={styles.hint}>未找到对应章节，请先批量生成或回目录确认</span>
      ) : (
        <div className={styles.drawerBody}>
          <div className={styles.drawerTips}>
            <span>{countContentChars(content)} 字</span>
            {scoreItems.length > 0 ? (
              <span>
                响应 {summary.covered}/{scoreItems.length}
              </span>
            ) : null}
            {summary.missing > 0 ? (
              <span className={styles.drawerTipWarn}>{summary.missing} 项未覆盖</span>
            ) : summary.weak > 0 ? (
              <span className={styles.drawerTipWarn}>{summary.weak} 项弱覆盖</span>
            ) : null}
            <span>内容由 AI 生成，请人工审核</span>
          </div>
          <Input.TextArea
            className={styles.drawerEditor}
            value={content}
            onChange={(e) => setContent(e.target.value)}
            autoSize={{ minRows: 14, maxRows: 28 }}
            disabled={writing}
          />
          <div>
            <div style={{ marginBottom: 6, color: 'var(--color-text-secondary)', fontSize: 12 }}>
              引用知识库
            </div>
            <Select
              mode="multiple"
              allowClear
              size="small"
              style={{ width: '100%' }}
              placeholder="写作时优先引用的资料"
              value={knowledgeIds}
              loading={savingKb}
              options={knowledgeOptions.map((it) => ({
                value: it.id,
                label: it.scope === 'system' ? `${it.title}（内置）` : it.title,
              }))}
              onChange={(ids: string[]) => {
                onKnowledgeChange(ids);
                void (async () => {
                  setSavingKb(true);
                  try {
                    const updated = await updateProject(projectId, { knowledge_ids: ids });
                    onKnowledgeChange(updated.knowledge_ids ?? ids);
                  } catch (err) {
                    message.error(err instanceof ApiError ? err.message : '保存知识库引用失败');
                  } finally {
                    setSavingKb(false);
                  }
                })();
              }}
              optionFilterProp="label"
              maxTagCount="responsive"
            />
          </div>
          <div>
            <strong>评分点对照</strong>
            <div className={styles.scoreList} style={{ marginTop: 8 }}>
              {scoreItems.length === 0 ? (
                <span className={styles.hint} style={{ padding: 0, textAlign: 'left' }}>
                  本章未映射评分点
                </span>
              ) : (
                hits.map((hit) => (
                  <div key={hit.item.id} className={styles.scoreItem}>
                    <div className={styles.scoreItemHead}>
                      <span>{hit.item.name}</span>
                      <Tag color={levelTagColor(hit.level)} bordered={false}>
                        {responseLevelLabel(hit.level)}
                      </Tag>
                    </div>
                    {(hit.item.detail || '').trim() ? (
                      <div style={{ fontSize: 12, color: 'var(--color-text-secondary)' }}>
                        {hit.item.detail}
                      </div>
                    ) : null}
                  </div>
                ))
              )}
            </div>
          </div>
        </div>
      )}
    </Drawer>
  );
}
