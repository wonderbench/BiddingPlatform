import { App } from 'antd';
import { useCallback, useState } from 'react';
import {
  ApiError,
  getOutline,
  getParseResult,
  listOutlineDirections,
  type BoqItem,
  type OutlineDirectionPublic,
  type OutlineNodePublic,
} from '../../../api/client';
import type { WritingStep } from '../../../layouts/WritingShell';
import { DEFAULT_SEGMENT_WORDS, type WordLengthMode } from '../../../components/LengthPresetModal';
import { coerceScoreItems, type ScoreItem } from '../../../utils/scoreItems';

/**
 * 目录页服务端数据：正式目录树（含 revision 与已保存基线）、编写方向、前序解析上下文。
 * savedTreeSig 是 useUnsavedGuard 的脏检查基线：tree 序列化与其不同即为未保存修改。
 */
export function useOutlineData(id: string) {
  const { message } = App.useApp();
  const [tree, setTree] = useState<OutlineNodePublic[]>([]);
  /** 服务端已落盘目录树的序列化基线：tree 与其不同即为未保存修改 */
  const [savedTreeSig, setSavedTreeSig] = useState('[]');
  const [outlineRevision, setOutlineRevision] = useState(1);
  const [directions, setDirections] = useState<OutlineDirectionPublic[]>([]);
  const [projectTitle, setProjectTitle] = useState('');
  const [reachedStep, setReachedStep] = useState<WritingStep>('outline');
  const [loading, setLoading] = useState(true);
  const [empty, setEmpty] = useState(true);
  const [wordLengthMode, setWordLengthMode] = useState<WordLengthMode>('smart');
  const [segmentWords, setSegmentWords] = useState(DEFAULT_SEGMENT_WORDS);
  /** 前序阶段上下文：评分 / 概况 / 清单（只读） */
  const [scoreItems, setScoreItems] = useState<ScoreItem[]>([]);
  const [overview, setOverview] = useState('');
  const [boqItems, setBoqItems] = useState<BoqItem[]>([]);
  const [boqText, setBoqText] = useState('');

  const loadDirections = useCallback(async () => {
    if (!id) return;
    try {
      const data = await listOutlineDirections(id);
      setDirections(data.items);
    } catch (err) {
      if (!(err instanceof ApiError && err.status === 404)) {
        const msg = err instanceof ApiError ? err.message : '编写方向加载失败';
        message.warning(msg);
      }
      setDirections([]);
    }
  }, [id, message]);

  const loadOutline = useCallback(async () => {
    if (!id) return;
    setLoading(true);
    try {
      const data = await getOutline(id);
      setTree(data.nodes);
      setSavedTreeSig(JSON.stringify(data.nodes));
      setOutlineRevision(data.revision ?? 1);
      setEmpty(data.nodes.length === 0);
    } catch (err) {
      setTree([]);
      setSavedTreeSig('[]');
      if (err instanceof ApiError && err.status === 404) {
        setEmpty(true);
      } else {
        const msg = err instanceof ApiError ? err.message : '加载失败';
        message.error(msg);
      }
    } finally {
      setLoading(false);
    }
  }, [id, message]);

  const loadParseContext = useCallback(async () => {
    if (!id) return;
    try {
      const parse = await getParseResult(id);
      const ov = parse.overview;
      let summary = '';
      if (ov && typeof ov === 'object' && !Array.isArray(ov)) {
        const s = (ov as Record<string, unknown>).summary;
        summary = typeof s === 'string' ? s : '';
      }
      setOverview(summary);
      setScoreItems(coerceScoreItems(parse.scores));
      setBoqItems(Array.isArray(parse.boq_items) ? (parse.boq_items as BoqItem[]) : []);
      setBoqText(typeof parse.boq === 'string' ? parse.boq : '');
    } catch {
      setOverview('');
      setScoreItems([]);
      setBoqItems([]);
      setBoqText('');
    }
  }, [id]);

  return {
    tree,
    setTree,
    savedTreeSig,
    setSavedTreeSig,
    outlineRevision,
    setOutlineRevision,
    directions,
    setDirections,
    projectTitle,
    setProjectTitle,
    reachedStep,
    setReachedStep,
    loading,
    empty,
    setEmpty,
    wordLengthMode,
    setWordLengthMode,
    segmentWords,
    setSegmentWords,
    scoreItems,
    overview,
    boqItems,
    boqText,
    loadDirections,
    loadOutline,
    loadParseContext,
  };
}

export type OutlineData = ReturnType<typeof useOutlineData>;
