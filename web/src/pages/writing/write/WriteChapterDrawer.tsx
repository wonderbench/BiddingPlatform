import { App, InputNumber, Modal, Select, Tag } from 'antd';
import { useEffect, useMemo, useRef, useState } from 'react';
import {
  ApiError,
  fetchImageKeywords,
  fetchProjectKnowledgePolicy,
  patchChapter,
  putProjectKnowledgePolicy,
  type ChapterPublic,
  type GalleryImagePublic,
  type KnowledgeItemPublic,
  type ProjectKnowledgeMode,
} from '../../../api/client';
import {
  responseLevelLabel,
  scanChapterScoreResponses,
  summarizeChapterResponses,
  type ScoreResponseLevel,
} from '../../../utils/scoreResponseScan';
import type { ScoreItem } from '../../../utils/scoreItems';
import { countContentChars } from '../../../utils/outlineTreeOps';
import {
  canAutoFetchImageKeywords,
  extractImageKeywords,
  getCachedImageKeywords,
  imageKeywordsCacheKey,
  markdownTableTemplate,
  markAutoFetchedImageKeywords,
  setCachedImageKeywords,
  stripMarkdownMedia,
} from './editorMediaOps';
import { WriteEditorToolbar, type EditorToolPanel } from './WriteEditorToolbar';
import { WriteImageInsertPanel } from './WriteImageInsertPanel';
import { WriteKnowledgeHitsPanel } from './WriteKnowledgeHitsPanel';
import { buildKnowledgeSelectOptionGroups } from '../../knowledge/knowledgeLabels';
import { WriteSelectionBubble, type WriteSelectionBubbleAction } from './WriteSelectionBubble';
import { WriteEditorErrorBoundary } from './WriteEditorErrorBoundary';
import { WriteVditorEditor, type WriteVditorEditorHandle } from './WriteVditorEditor';
import {
  runParagraphOpOnContent,
  runTextTransformOnSelection,
  textTransformActionFor,
} from './writeSelectionActions';
import styles from './WritePage.module.css';

const HISTORY_CAP = 50;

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

/** 右侧内嵌编辑分栏（对齐小晓 splitter-right，非遮罩 Drawer） */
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
  onKnowledgeBusyChange,
  openImagesToken = 0,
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
  onKnowledgeBusyChange?: (busy: boolean) => void;
  /** 递增时打开插图面板（补充插图入口） */
  openImagesToken?: number;
}) {
  const { message, modal } = App.useApp();
  const [content, setContent] = useState('');
  const [saving, setSaving] = useState(false);
  const [savingKb, setSavingKb] = useState(false);
  const [kbMode, setKbMode] = useState<ProjectKnowledgeMode>('auto');
  const [activePanel, setActivePanel] = useState<EditorToolPanel>(null);
  const [fullscreen, setFullscreen] = useState(false);
  const [history, setHistory] = useState<string[]>([]);
  const [future, setFuture] = useState<string[]>([]);
  const [tableOpen, setTableOpen] = useState(false);
  const [tableRows, setTableRows] = useState(2);
  const [tableCols, setTableCols] = useState(3);
  const [keywords, setKeywords] = useState<string[]>([]);
  const [kwLoading, setKwLoading] = useState(false);
  const applyingHistoryRef = useRef(false);
  const editorRef = useRef<WriteVditorEditorHandle>(null);
  const [editorEpoch, setEditorEpoch] = useState(0);
  const [selectionBubble, setSelectionBubble] = useState<{
    text: string;
    rect: DOMRect | null;
  } | null>(null);
  const [selectionBusy, setSelectionBusy] = useState(false);

  useEffect(() => {
    if (!chapter) return;
    applyingHistoryRef.current = true;
    setContent(chapter.content_md);
    setHistory([]);
    setFuture([]);
    setActivePanel(null);
    setFullscreen(false);
    setTableOpen(false);
    setKeywords([]);
    setSelectionBubble(null);
  }, [chapter?.id, chapter?.content_md]);

  useEffect(() => {
    if (!open) {
      setActivePanel(null);
      setFullscreen(false);
      setTableOpen(false);
      setSelectionBubble(null);
    }
  }, [open]);

  useEffect(() => {
    if (open && openImagesToken > 0) {
      setActivePanel('images');
    }
  }, [open, openImagesToken]);

  useEffect(() => {
    if (!open || !projectId) return;
    let cancelled = false;
    void (async () => {
      try {
        const policy = await fetchProjectKnowledgePolicy(projectId);
        if (cancelled) return;
        setKbMode(policy.mode);
        onKnowledgeChange(policy.knowledge_ids);
      } catch {
        /* 抽屉内局部失败不阻断编辑 */
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [open, projectId, onKnowledgeChange]);

  const hits = useMemo(
    () => scanChapterScoreResponses(content, scoreItems),
    [content, scoreItems],
  );
  const summary = useMemo(() => summarizeChapterResponses(hits), [hits]);

  const knowledgeSelectOptions = useMemo(
    () => buildKnowledgeSelectOptionGroups(knowledgeOptions),
    [knowledgeOptions],
  );

  const loadKeywords = async (force = false) => {
    if (!projectId || !chapter) return;
    const excerpt = content.slice(0, 3000);
    const cacheKey = imageKeywordsCacheKey(projectId, chapter.outline_node_id, excerpt);
    const cached = getCachedImageKeywords(cacheKey);
    if (!force && cached?.length) {
      setKeywords(cached);
      return;
    }
    // 自动打开节流：短时间内改用本地粗提，避免反复同步打 LLM
    if (!force && !canAutoFetchImageKeywords(chapter.id)) {
      setKeywords(extractImageKeywords(chapter.title, content));
      return;
    }

    setKwLoading(true);
    try {
      if (!force) markAutoFetchedImageKeywords(chapter.id);
      const res = await fetchImageKeywords(projectId, {
        outline_node_id: chapter.outline_node_id,
        content_excerpt: excerpt || undefined,
      });
      const list = res.keywords.filter(Boolean);
      const next = list.length ? list : extractImageKeywords(chapter.title, content);
      setKeywords(next);
      setCachedImageKeywords(cacheKey, next);
    } catch (e) {
      const fallback = extractImageKeywords(chapter.title, content);
      setKeywords(fallback);
      if (force) {
        message.warning(e instanceof ApiError ? e.message : '关键词生成失败，已用本地提取');
      }
    } finally {
      setKwLoading(false);
    }
  };

  useEffect(() => {
    if (activePanel !== 'images' || !chapter) return;
    void loadKeywords(false);
  }, [activePanel, chapter?.id]);

  if (!open) return null;

  const applyContent = (next: string, opts?: { recordHistory?: boolean }) => {
    const record = opts?.recordHistory !== false;
    if (record && !applyingHistoryRef.current && next !== content) {
      setHistory((h) => [...h.slice(-(HISTORY_CAP - 1)), content]);
      setFuture([]);
    }
    applyingHistoryRef.current = false;
    setContent(next);
  };

  const undo = () => {
    if (!history.length) return;
    const prev = history[history.length - 1];
    setFuture((f) => [content, ...f].slice(0, HISTORY_CAP));
    setHistory((h) => h.slice(0, -1));
    applyingHistoryRef.current = true;
    setContent(prev);
  };

  const redo = () => {
    if (!future.length) return;
    const [next, ...rest] = future;
    setHistory((h) => [...h.slice(-(HISTORY_CAP - 1)), content]);
    setFuture(rest);
    applyingHistoryRef.current = true;
    setContent(next);
  };

  const save = async () => {
    if (!projectId || !chapter) return;
    setSaving(true);
    try {
      const updated = await patchChapter(projectId, chapter.id, {
        content_md: content,
        expected_version: chapter.version,
      });
      onSaved(updated);
      message.success('已保存');
    } catch (e) {
      message.error(e instanceof ApiError ? e.message : '保存失败');
    } finally {
      setSaving(false);
    }
  };

  const confirmInsertTable = () => {
    applyContent(`${content.trimEnd()}${markdownTableTemplate(tableRows, tableCols)}`);
    setTableOpen(false);
    message.success('已插入表格模板');
  };

  const insertImage = (img: GalleryImagePublic) => {
    applyContent(`${content.trimEnd()}\n![${img.name}](${img.url})\n`);
    message.success('已插入图片');
  };

  const clearSelectionBubble = () => setSelectionBubble(null);

  const handleSelectionBubbleAction = async (action: WriteSelectionBubbleAction) => {
    if (!chapter || !selectionBubble?.text.trim()) return;
    const selected = selectionBubble.text;

    if (action === 'summarize_image') {
      setActivePanel('images');
      clearSelectionBubble();
      return;
    }

    if (action === 'up' || action === 'down' || action === 'delete') {
      const next = runParagraphOpOnContent(content, selected, action);
      if (next === null) {
        message.warning(action === 'delete' ? '未找到对应段落' : '无法移动该段落');
        return;
      }
      applyContent(next);
      clearSelectionBubble();
      return;
    }

    const transformAction = textTransformActionFor(action);
    const editor = editorRef.current;
    if (!transformAction || !editor) return;

    setSelectionBusy(true);
    try {
      const next = await runTextTransformOnSelection(
        projectId,
        chapter.outline_node_id,
        transformAction,
        selected,
        editor,
      );
      applyContent(next);
      clearSelectionBubble();
    } catch (e) {
      message.error(e instanceof ApiError ? e.message : 'AI 改写失败');
    } finally {
      setSelectionBusy(false);
    }
  };

  const clearMedia = () => {
    modal.confirm({
      title: '清除本段图表？',
      content: '将移除 Markdown 图片与表格，正文文字保留。',
      okText: '清除',
      okButtonProps: { danger: true },
      onOk: () => {
        const next = stripMarkdownMedia(content);
        if (next === content.trim()) {
          message.info('本段没有可清除的图片或表格');
          return;
        }
        applyContent(next);
        message.success('已清除图表');
      },
    });
  };

  const paneClass = fullscreen
    ? `${styles.editorPane} ${styles.editorPaneFullscreen}`
    : styles.editorPane;

  return (
    <aside className={paneClass} aria-label="正文编辑">
      <WriteEditorToolbar
        title={chapter?.title ?? '正文'}
        hasContent={Boolean(content.trim())}
        writing={writing}
        saving={saving}
        fullscreen={fullscreen}
        activePanel={activePanel}
        canUndo={history.length > 0}
        canRedo={future.length > 0}
        onRewrite={onRewrite}
        onSave={() => void save()}
        onTogglePanel={(panel) => setActivePanel((cur) => (cur === panel ? null : panel))}
        onClearMedia={clearMedia}
        onInsertTable={() => setTableOpen(true)}
        onUndo={undo}
        onRedo={redo}
        onToggleFullscreen={() => setFullscreen((v) => !v)}
        onClose={() => {
          setFullscreen(false);
          onClose();
        }}
      />

      {!chapter ? (
        <div className={styles.hint}>未找到对应章节，请先批量生成或回目录确认</div>
      ) : (
        <div className={styles.editorMain}>
          <div className={styles.editorScroll}>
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
              <span className={styles.drawerTipMuted}>内容由 AI 生成，请人工审核</span>
            </div>
            <WriteEditorErrorBoundary onRetry={() => setEditorEpoch((n) => n + 1)}>
              <WriteVditorEditor
                key={`${chapter.id}-${editorEpoch}`}
                ref={editorRef}
                value={content}
                onChange={(next) => applyContent(next)}
                disabled={writing}
                onSelectionChange={(sel) => {
                  if (writing || selectionBusy) return;
                  setSelectionBubble(sel);
                }}
              />
            </WriteEditorErrorBoundary>
            <WriteSelectionBubble
              visible={Boolean(selectionBubble?.text && selectionBubble.rect)}
              anchorRect={selectionBubble?.rect ?? null}
              loading={selectionBusy}
              onAction={(action) => void handleSelectionBubbleAction(action)}
              onClose={clearSelectionBubble}
            />
            {/* 全屏沉浸态隐藏附属配置，避免干扰正文阅读 */}
            {!fullscreen ? (
              <>
            <div className={styles.editorField}>
              <div className={styles.editorFieldLabel}>项目知识策略</div>
              <Select
                size="small"
                className={styles.editorSelect}
                value={kbMode}
                loading={savingKb}
                options={[
                  { value: 'auto', label: '自动召回' },
                  { value: 'selected', label: '指定资料' },
                  { value: 'none', label: '不使用' },
                ]}
                onChange={(nextMode: ProjectKnowledgeMode) => {
                  setKbMode(nextMode);
                  const nextIds = nextMode === 'selected' ? knowledgeIds : [];
                  if (nextMode !== 'selected') onKnowledgeChange([]);
                  void (async () => {
                    setSavingKb(true);
                    onKnowledgeBusyChange?.(true);
                    try {
                      const updated = await putProjectKnowledgePolicy(projectId, {
                        mode: nextMode,
                        knowledge_ids: nextIds,
                      });
                      setKbMode(updated.mode);
                      onKnowledgeChange(updated.knowledge_ids);
                    } catch (err) {
                      message.error(err instanceof ApiError ? err.message : '保存知识策略失败');
                    } finally {
                      setSavingKb(false);
                      onKnowledgeBusyChange?.(false);
                    }
                  })();
                }}
              />
              {kbMode === 'selected' ? (
                <Select
                  mode="multiple"
                  allowClear
                  size="small"
                  className={styles.editorSelect}
                  style={{ marginTop: 8 }}
                  placeholder="选择写作时引用的资料"
                  value={knowledgeIds}
                  loading={savingKb}
                  options={knowledgeSelectOptions}
                  onChange={(ids: string[]) => {
                    onKnowledgeChange(ids);
                    if (ids.length === 0) {
                      message.warning('指定资料模式至少选择一份');
                      return;
                    }
                    void (async () => {
                      setSavingKb(true);
                      onKnowledgeBusyChange?.(true);
                      try {
                        const updated = await putProjectKnowledgePolicy(projectId, {
                          mode: 'selected',
                          knowledge_ids: ids,
                        });
                        setKbMode(updated.mode);
                        onKnowledgeChange(updated.knowledge_ids);
                      } catch (err) {
                        message.error(err instanceof ApiError ? err.message : '保存知识策略失败');
                      } finally {
                        setSavingKb(false);
                        onKnowledgeBusyChange?.(false);
                      }
                    })();
                  }}
                  optionFilterProp="label"
                  maxTagCount="responsive"
                />
              ) : null}
            </div>
            <div className={styles.editorField}>
              <div className={styles.editorFieldLabel}>评分点对照</div>
              <div className={styles.scoreList}>
                {scoreItems.length === 0 ? (
                  <span className={styles.scoreEmpty}>本章未映射评分点</span>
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
                        <div className={styles.scoreItemDetail}>{hit.item.detail}</div>
                      ) : null}
                    </div>
                  ))
                )}
              </div>
            </div>
              </>
            ) : null}
          </div>

          {activePanel === 'knowledge' ? (
            <WriteKnowledgeHitsPanel
              projectId={projectId}
              chapterId={chapter.id}
              chapterVersion={chapter.version}
              knowledgeOptions={knowledgeOptions}
              onClose={() => setActivePanel(null)}
            />
          ) : null}

          {activePanel === 'images' ? (
            <WriteImageInsertPanel
              keywords={keywords}
              keywordsLoading={kwLoading}
              onRefreshKeywords={() => void loadKeywords(true)}
              onInsert={insertImage}
              onClose={() => setActivePanel(null)}
            />
          ) : null}
        </div>
      )}

      <Modal
        title="插入表格"
        open={tableOpen}
        okText="插入"
        onCancel={() => setTableOpen(false)}
        onOk={confirmInsertTable}
        destroyOnHidden
      >
        <div className={styles.tableDims}>
          <label>
            行数
            <InputNumber min={1} max={20} value={tableRows} onChange={(v) => setTableRows(v ?? 2)} />
          </label>
          <label>
            列数
            <InputNumber min={2} max={8} value={tableCols} onChange={(v) => setTableCols(v ?? 3)} />
          </label>
        </div>
      </Modal>
    </aside>
  );
}
