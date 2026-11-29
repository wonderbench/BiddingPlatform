import { App, InputNumber, Modal } from 'antd';
import { useUnsavedGuard } from '../../../hooks/useUnsavedGuard';
import { useEffect, useMemo, useRef, useState } from 'react';
import {
  ApiError,
  fetchProjectKnowledgePolicy,
  getChapter,
  patchChapter,
  type ChapterPublic,
  type GalleryImagePublic,
  type KnowledgeItemPublic,
  type ProjectKnowledgeMode,
} from '../../../api/client';
import {
  scanChapterScoreResponses,
  summarizeChapterResponses,
} from '../../../utils/scoreResponseScan';
import type { ScoreItem } from '../../../utils/scoreItems';
import { countContentChars } from '../../../utils/outlineTreeOps';
import { markdownTableTemplate, stripMarkdownMedia } from './editorMediaOps';
import { WriteEditorToolbar, type EditorToolPanel } from './WriteEditorToolbar';
import { WriteImageInsertPanel } from './WriteImageInsertPanel';
import { WriteKnowledgeHitsPanel } from './WriteKnowledgeHitsPanel';
import { WriteProjectKnowledgeField } from './WriteProjectKnowledgeField';
import { WriteChapterScorePanel } from './WriteChapterScorePanel';
import { WriteSelectionBubble } from './WriteSelectionBubble';
import { WriteEditorErrorBoundary } from './WriteEditorErrorBoundary';
import { WriteVditorEditor, type WriteVditorEditorHandle } from './WriteVditorEditor';
import { ChapterConflictModal } from './ChapterConflictModal';
import { ChapterLeaseAlert } from './ChapterLeaseAlert';
import { useChapterContentHistory } from './useChapterContentHistory';
import { useChapterEditLease } from './useChapterEditLease';
import { useChapterImageKeywords } from './useChapterImageKeywords';
import { useChapterSelectionActions } from './useChapterSelectionActions';
import styles from './WritePage.module.css';

/** 后端 ChapterVersionConflictError 业务码 */
const CHAPTER_VERSION_CONFLICT_CODE = 40964;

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
  const [saving, setSaving] = useState(false);
  const [saveFailed, setSaveFailed] = useState(false);
  const [savingKb, setSavingKb] = useState(false);
  const [kbSaveFailed, setKbSaveFailed] = useState(false);
  const [kbMode, setKbMode] = useState<ProjectKnowledgeMode>('auto');
  const [activePanel, setActivePanel] = useState<EditorToolPanel>(null);
  const [fullscreen, setFullscreen] = useState(false);
  const [tableOpen, setTableOpen] = useState(false);
  const [tableRows, setTableRows] = useState(2);
  const [tableCols, setTableCols] = useState(3);
  const editorRef = useRef<WriteVditorEditorHandle>(null);
  const [editorEpoch, setEditorEpoch] = useState(0);
  const [conflictMsg, setConflictMsg] = useState<string | null>(null);
  const [reloading, setReloading] = useState(false);
  const otherEditor = useChapterEditLease(open, projectId, chapter?.id);
  const { content, applyContent, undo, redo, canUndo, canRedo } =
    useChapterContentHistory(chapter);
  const {
    selectionBubble,
    setSelectionBubble,
    selectionBusy,
    clearSelectionBubble,
    handleSelectionBubbleAction,
  } = useChapterSelectionActions({
    projectId,
    chapter,
    content,
    editorRef,
    applyContent,
    setActivePanel,
  });

  const chapterId = chapter?.id;
  const chapterMd = chapter?.content_md;
  // 以下三段均在渲染期调整状态（避免在 effect 内同步 setState）
  // 1) 切章或服务端正文变化：收起面板与浮层
  const [seenChapter, setSeenChapter] = useState<{ id?: string; md?: string }>({});
  if (seenChapter.id !== chapterId || seenChapter.md !== chapterMd) {
    setSeenChapter({ id: chapterId, md: chapterMd });
    if (chapterId !== undefined) {
      setActivePanel(null);
      setFullscreen(false);
      setTableOpen(false);
      setSelectionBubble(null);
    }
  }
  // 2) 抽屉关闭：收起面板与浮层
  if (!open && (activePanel !== null || fullscreen || tableOpen || selectionBubble !== null)) {
    setActivePanel(null);
    setFullscreen(false);
    setTableOpen(false);
    setSelectionBubble(null);
  }
  // 3) 补充插图入口令牌递增：打开插图面板
  const [seenImages, setSeenImages] = useState({ open, token: openImagesToken });
  if (seenImages.open !== open || seenImages.token !== openImagesToken) {
    setSeenImages({ open, token: openImagesToken });
    if (open && openImagesToken > 0) setActivePanel('images');
  }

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

  const { keywords, kwLoading, loadKeywords } = useChapterImageKeywords(
    projectId,
    chapter,
    content,
    activePanel,
  );

  // Hook 须在 `if (!open) return null` 之前调用，保证每次渲染顺序一致
  const contentDirty = open && Boolean(chapter) && content !== (chapter?.content_md ?? '');
  useUnsavedGuard(contentDirty, { message: '当前章节正文尚未保存，离开后修改将丢失。' });

  if (!open) return null;

  const save = async () => {
    if (!projectId || !chapter) return;
    setSaving(true);
    setSaveFailed(false);
    try {
      const updated = await patchChapter(projectId, chapter.id, {
        content_md: content,
        expected_version: chapter.version,
      });
      onSaved(updated);
      setSaveFailed(false);
      message.success('已保存');
    } catch (e) {
      setSaveFailed(true);
      if (e instanceof ApiError && e.code === CHAPTER_VERSION_CONFLICT_CODE) {
        setConflictMsg(e.message);
      } else {
        message.error(e instanceof ApiError ? e.message : '保存失败');
      }
    } finally {
      setSaving(false);
    }
  };

  const reloadLatest = async () => {
    if (!chapter) return;
    setReloading(true);
    try {
      const fresh = await getChapter(projectId, chapter.id);
      onSaved(fresh);
      // 服务端正文与旧版本相同时 effect 不会触发，显式覆盖编辑区
      applyContent(fresh.content_md);
      setSaveFailed(false);
      setConflictMsg(null);
    } catch (e) {
      message.error(e instanceof ApiError ? e.message : '载入失败');
    } finally {
      setReloading(false);
    }
  };

  const requestClose = () => {
    const finish = () => {
      setFullscreen(false);
      onClose();
    };
    if (!contentDirty) {
      finish();
      return;
    }
    modal.confirm({
      title: '尚未保存本章修改',
      content: '保存后关闭，或放弃未保存内容。点取消继续编辑。',
      okText: '保存并关闭',
      cancelText: '放弃',
      okButtonProps: { type: 'primary' },
      cancelButtonProps: { danger: true },
      onOk: async () => {
        await save();
        finish();
      },
      onCancel: finish,
    });
  };

  const pendingSelected =
    kbMode === 'selected' && knowledgeIds.length === 0;
  // dirty / saving / failed 时阻断 AI；人工编辑仍可用
  const aiBlocked =
    writing ||
    saving ||
    savingKb ||
    saveFailed ||
    kbSaveFailed ||
    contentDirty ||
    pendingSelected;

  const confirmInsertTable = () => {
    applyContent(`${content.trimEnd()}${markdownTableTemplate(tableRows, tableCols)}`);
    setTableOpen(false);
    message.success('已插入表格模板');
  };

  const insertImage = (img: GalleryImagePublic) => {
    const snippet = `\n![${img.name}](${img.url})\n`;
    const editor = editorRef.current;
    if (editor) {
      editor.replaceSelection(snippet);
    } else {
      applyContent(`${content.trimEnd()}${snippet}`);
    }
    message.success('已在光标处插入图片');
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
        aiBlocked={aiBlocked}
        saving={saving}
        fullscreen={fullscreen}
        activePanel={activePanel}
        canUndo={canUndo}
        canRedo={canRedo}
        onRewrite={() => {
          if (aiBlocked) {
            if (contentDirty) message.warning('请先保存正文后再生成');
            else if (pendingSelected) message.warning('指定资料模式请先选择至少一份资料');
            else if (saveFailed || kbSaveFailed) message.warning('请先处理保存失败后再生成');
            else message.warning('保存中，请稍候');
            return;
          }
          onRewrite();
        }}
        onSave={() => void save()}
        onTogglePanel={(panel) => setActivePanel((cur) => (cur === panel ? null : panel))}
        onClearMedia={clearMedia}
        onInsertTable={() => setTableOpen(true)}
        onUndo={undo}
        onRedo={redo}
        onToggleFullscreen={() => setFullscreen((v) => !v)}
        onClose={requestClose}
      />

      {!chapter ? (
        <div className={styles.hint}>未找到对应章节，请先批量生成或回目录确认</div>
      ) : (
        <div className={styles.editorMain}>
          <div className={styles.editorScroll}>
            <ChapterLeaseAlert editor={otherEditor} />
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
            <WriteProjectKnowledgeField
              projectId={projectId}
              kbMode={kbMode}
              knowledgeIds={knowledgeIds}
              knowledgeOptions={knowledgeOptions}
              savingKb={savingKb}
              disabled={writing}
              onModeChange={setKbMode}
              onIdsChange={onKnowledgeChange}
              onSavingChange={setSavingKb}
              onBusyChange={onKnowledgeBusyChange}
              onSaveFailedChange={setKbSaveFailed}
            />
            <WriteChapterScorePanel scoreItems={scoreItems} hits={hits} />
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

      <ChapterConflictModal
        open={conflictMsg !== null}
        message={conflictMsg ?? ''}
        localContent={content}
        reloading={reloading}
        onReload={() => void reloadLatest()}
        onClose={() => setConflictMsg(null)}
      />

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
