import { App } from 'antd';
import { useState, type RefObject } from 'react';
import { ApiError, type ChapterPublic } from '../../../api/client';
import type { EditorToolPanel } from './WriteEditorToolbar';
import type { WriteSelectionBubbleAction } from './WriteSelectionBubble';
import type { WriteVditorEditorHandle } from './WriteVditorEditor';
import {
  runParagraphOpOnContent,
  runTextTransformOnSelection,
  textTransformActionFor,
} from './writeSelectionActions';

type SelectionBubble = { text: string; rect: DOMRect | null } | null;

/** 选区气泡：段落上移/下移/删除、AI 改写与转插图面板。 */
export function useChapterSelectionActions({
  projectId,
  chapter,
  content,
  editorRef,
  applyContent,
  setActivePanel,
}: {
  projectId: string;
  chapter: ChapterPublic | null;
  content: string;
  editorRef: RefObject<WriteVditorEditorHandle | null>;
  applyContent: (next: string) => void;
  setActivePanel: (panel: EditorToolPanel) => void;
}) {
  const { message } = App.useApp();
  const [selectionBubble, setSelectionBubble] = useState<SelectionBubble>(null);
  const [selectionBusy, setSelectionBusy] = useState(false);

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

  return {
    selectionBubble,
    setSelectionBubble,
    selectionBusy,
    clearSelectionBubble,
    handleSelectionBubbleAction,
  };
}
