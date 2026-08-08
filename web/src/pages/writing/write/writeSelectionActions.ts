import { fetchTextTransform, type TextTransformAction } from '../../../api/client';
import { deleteBlockContaining, moveBlockContaining } from './selectionParagraphOps';
import type { WriteSelectionBubbleAction } from './WriteSelectionBubble';
import type { WriteVditorEditorHandle } from './WriteVditorEditor';

const TEXT_TRANSFORM_MAP: Partial<Record<WriteSelectionBubbleAction, TextTransformAction>> = {
  expand: 'expand',
  shrink: 'shrink',
  rewrite: 'rewrite',
  summarize_table: 'summarize_table',
};

export function isTextTransformBubbleAction(
  action: WriteSelectionBubbleAction,
): action is keyof typeof TEXT_TRANSFORM_MAP & WriteSelectionBubbleAction {
  return action in TEXT_TRANSFORM_MAP;
}

export async function runTextTransformOnSelection(
  projectId: string,
  outlineNodeId: string,
  action: TextTransformAction,
  selectedText: string,
  editor: WriteVditorEditorHandle,
): Promise<string> {
  const res = await fetchTextTransform(projectId, {
    outline_node_id: outlineNodeId,
    action,
    selected_text: selectedText,
  });
  editor.replaceSelection(res.text);
  return editor.getValue();
}

export function runParagraphOpOnContent(
  md: string,
  selectedText: string,
  action: 'up' | 'down' | 'delete',
): string | null {
  if (action === 'delete') return deleteBlockContaining(md, selectedText);
  return moveBlockContaining(md, selectedText, action);
}

export function textTransformActionFor(
  action: WriteSelectionBubbleAction,
): TextTransformAction | null {
  return TEXT_TRANSFORM_MAP[action] ?? null;
}
