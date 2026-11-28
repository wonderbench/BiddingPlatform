import { App } from 'antd';
import { useMemo, useState } from 'react';
import { ApiError } from '../../../api/client';
import { findOutlineNode } from '../../../utils/outlineTreeOps';
import { isAbortError } from './chapterProgress';
import { saveWriteSettingsAndMaybeRewrite } from './saveWriteSettingsAndMaybeRewrite';
import type { WriteParagraphSettingsSave } from './WriteParagraphSettingsModal';
import type { WriteData } from './useWriteData';
import type { WriteDrawer } from './useWriteDrawer';
import type { WriteJob } from './useWriteJob';
import { collectDescendantLeafIds } from './writeMeta';

/** 段落设置弹窗：edit=树行设置；rewrite=编辑栏先设后编。保存后按需触发重写。 */
export function useWriteSettings(
  id: string,
  data: WriteData,
  drawer: WriteDrawer,
  job: WriteJob,
  setSettingsSaving: (v: boolean) => void,
) {
  const { message } = App.useApp();
  const { tree, outlineRevision, writeMeta, chapterByNode, setTree, setOutlineRevision, setWriteMeta, load } =
    data;
  const [settingsNodeId, setSettingsNodeId] = useState<string | null>(null);
  const [settingsMode, setSettingsMode] = useState<'edit' | 'rewrite'>('edit');

  const settingsNode = settingsNodeId ? findOutlineNode(tree, settingsNodeId) : null;
  const settingsIsLeaf = Boolean(settingsNode && !settingsNode.children?.length);
  const settingsInitialMeta = useMemo(() => {
    if (!settingsNode) return null;
    if (settingsIsLeaf) return writeMeta.get(settingsNode.id) ?? null;
    const firstLeafId = collectDescendantLeafIds(settingsNode)[0];
    return (
      (firstLeafId ? writeMeta.get(firstLeafId) : null) ??
      writeMeta.get(settingsNode.id) ??
      null
    );
  }, [settingsNode, settingsIsLeaf, writeMeta]);

  const openSettings = (nodeId: string) => {
    setSettingsMode('edit');
    setSettingsNodeId(nodeId);
  };

  const rewriteDrawer = () => {
    if (!drawer.drawerNodeId) return;
    setSettingsMode('rewrite');
    setSettingsNodeId(drawer.drawerNodeId);
  };

  const closeSettings = () => {
    setSettingsNodeId(null);
    setSettingsMode('edit');
  };

  const onSaveSettings = async (payload: WriteParagraphSettingsSave) => {
    if (!id) return;
    const mode = settingsMode;
    setSettingsSaving(true);
    try {
      await saveWriteSettingsAndMaybeRewrite(payload, {
        projectId: id,
        tree,
        outlineRevision,
        writeMeta,
        chapterByNode,
        settingsMode: mode,
        findOutlineNode,
        setTree,
        setOutlineRevision,
        setWriteMeta,
        waitWriteJob: job.waitWriteJobWithPoll,
        runWriteJob: job.runWriteJob,
        load,
        isAbortError,
        setWriting: job.setWriting,
        message,
      });
      setSettingsNodeId(null);
      setSettingsMode('edit');
    } catch (e) {
      message.error(e instanceof ApiError ? e.message : '保存设置失败');
    } finally {
      setSettingsSaving(false);
    }
  };

  return {
    settingsNodeId,
    settingsMode,
    settingsNode,
    settingsIsLeaf,
    settingsInitialMeta,
    openSettings,
    rewriteDrawer,
    closeSettings,
    onSaveSettings,
  };
}
