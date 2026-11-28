import { App } from 'antd';
import { useMemo, useState } from 'react';
import { listChapters } from '../../../api/client';
import { countContentChars, findOutlineNode } from '../../../utils/outlineTreeOps';
import { resolveScoresByRefs } from '../../../utils/scoreCoverage';
import type { ScoreItem } from '../../../utils/scoreItems';
import { chapterNeedsBodyHydrate, mergeChapterBodies } from './chapterProgress';
import type { WriteData } from './useWriteData';

/** 右侧章节编辑抽屉：当前节点、按需补拉正文、「补充插图」入口令牌。 */
export function useWriteDrawer(id: string, data: WriteData) {
  const { message } = App.useApp();
  const { tree, scoreItems, leaves, chapterByNode, setChapters, bodyHydratePending } = data;
  const [drawerNodeId, setDrawerNodeId] = useState<string | null>(null);
  const [openImagesToken, setOpenImagesToken] = useState(0);

  const drawerChapter = drawerNodeId ? chapterByNode.get(drawerNodeId) ?? null : null;
  const drawerScores = useMemo(() => {
    if (!drawerNodeId) return [] as ScoreItem[];
    const node = findOutlineNode(tree, drawerNodeId);
    return resolveScoresByRefs(scoreItems, node?.score_refs);
  }, [drawerNodeId, tree, scoreItems]);

  const openLeaf = (nodeId: string) => {
    setDrawerNodeId(nodeId);
    const ch = chapterByNode.get(nodeId);
    if (
      id &&
      ch &&
      chapterNeedsBodyHydrate(ch) &&
      !bodyHydratePending.has(ch.id)
    ) {
      bodyHydratePending.add(ch.id);
      void listChapters(id)
        .then((full) => {
          setChapters((prev) => mergeChapterBodies(prev, full.chapters));
          bodyHydratePending.delete(ch.id);
        })
        .catch(() => {
          bodyHydratePending.delete(ch.id);
        });
    }
  };

  /** 补充插图：先定位到一个正文节点，再通知抽屉打开插图面板 */
  const openImagesForCurrent = () => {
    if (leaves.length === 0) {
      message.warning('暂无正文节点');
      return;
    }
    if (!drawerNodeId) {
      const withContent = leaves.find(
        (l) => countContentChars(chapterByNode.get(l.id)?.content_md) > 0,
      );
      setDrawerNodeId(withContent?.id ?? leaves[0].id);
    }
    setOpenImagesToken((t) => t + 1);
  };

  return {
    drawerNodeId,
    setDrawerNodeId,
    openImagesToken,
    drawerChapter,
    drawerScores,
    openLeaf,
    openImagesForCurrent,
  };
}

export type WriteDrawer = ReturnType<typeof useWriteDrawer>;
