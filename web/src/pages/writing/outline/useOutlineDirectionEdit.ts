import { App } from 'antd';
import { useState } from 'react';
import type { OutlineDirectionPublic, OutlineTreePublic } from '../../../api/client';
import type { OutlineData } from './useOutlineData';

/** 编写方向的单条编辑 / 批量编辑弹窗状态及落库后的本地同步。 */
export function useOutlineDirectionEdit(data: OutlineData) {
  const { message } = App.useApp();
  const { setDirections, setTree, setSavedTreeSig, setOutlineRevision, setEmpty, loadOutline } = data;
  const [editDir, setEditDir] = useState<OutlineDirectionPublic | null>(null);
  const [batchEditOpen, setBatchEditOpen] = useState(false);

  const onDirectionApplied = (updated: OutlineDirectionPublic, outline?: OutlineTreePublic) => {
    setDirections((prev) => prev.map((d) => (d.id === updated.id ? updated : d)));
    if (outline) {
      setTree(outline.nodes);
      setSavedTreeSig(JSON.stringify(outline.nodes));
      setOutlineRevision(outline.revision ?? 1);
      setEmpty(outline.nodes.length === 0);
    }
    setEditDir(null);
    message.success('已更新编写方向');
  };

  const onBatchDirectionsChanged = (items: OutlineDirectionPublic[]) => {
    setDirections(items);
  };

  const onBatchDirectionsSaved = (
    items: OutlineDirectionPublic[],
    regeneratedOutline?: boolean,
  ) => {
    setDirections(items);
    setBatchEditOpen(false);
    if (regeneratedOutline) {
      void loadOutline();
    }
  };

  return {
    editDir,
    setEditDir,
    batchEditOpen,
    setBatchEditOpen,
    onDirectionApplied,
    onBatchDirectionsChanged,
    onBatchDirectionsSaved,
  };
}
