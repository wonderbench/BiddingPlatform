import { App } from 'antd';
import { useState } from 'react';
import type { NavigateFunction } from 'react-router-dom';
import {
  ApiError,
  confirmOutline,
  fetchProject,
  flattenOutlineNodes,
  saveOutline,
} from '../../../api/client';
import type { LengthPresetValue } from '../../../components/LengthPresetModal';
import { rememberJob } from '../jobSession';
import { attachOutlineJob } from '../outlineJobAttach';
import { resolveReachedWritingStep } from '../resolveReachedWritingStep';
import type { OutlineData } from './useOutlineData';
import type { OutlineGeneration } from './useOutlineGeneration';

/**
 * 目录保存与「下一步」：保存带 expected_revision，成功后刷新 savedTreeSig 基线；
 * 确认目录时按篇幅配置落档，智能分配走 Job 等待后再进入正文。
 */
export function useOutlineSave(
  id: string,
  data: OutlineData,
  gen: OutlineGeneration,
  nodeCount: number,
  navigate: NavigateFunction,
) {
  const { message } = App.useApp();
  const {
    tree,
    outlineRevision,
    reachedStep,
    setOutlineRevision,
    setSavedTreeSig,
    setEmpty,
    setReachedStep,
    setWordLengthMode,
    setSegmentWords,
  } = data;
  const { setGenPhase, activeJobIdRef } = gen;
  const [saving, setSaving] = useState(false);
  const [lengthOpen, setLengthOpen] = useState(false);
  const canBrowseWrite = reachedStep === 'write';

  const onSave = async () => {
    if (!id) return;
    setSaving(true);
    try {
      const nodes = flattenOutlineNodes(tree);
      const saved = await saveOutline(id, { nodes, expected_revision: outlineRevision });
      setOutlineRevision(saved.revision ?? outlineRevision);
      setSavedTreeSig(JSON.stringify(tree));
      message.success('已保存');
      setEmpty(nodes.length === 0);
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '保存失败';
      message.error(msg);
    } finally {
      setSaving(false);
    }
  };

  const onConfirmNext = async () => {
    if (!id) return;
    // 正文阶段可能已到达；以最新项目进度为准，避免重复弹篇幅配置。
    const project = await fetchProject(id).catch(() => null);
    const latestReached = project
      ? resolveReachedWritingStep(project.current_step)
      : reachedStep;
    if (project) setReachedStep(latestReached);
    if (latestReached === 'write') {
      setLengthOpen(false);
      navigate(`/bids/${id}/write`);
      return;
    }
    if (nodeCount === 0) {
      message.warning('请先生成或编写目录');
      return;
    }
    setLengthOpen(true);
  };

  const onLengthConfirm = async (value: LengthPresetValue) => {
    if (!id) return;
    setSaving(true);
    try {
      const saved = await saveOutline(id, {
        nodes: flattenOutlineNodes(tree),
        expected_revision: outlineRevision,
      });
      setOutlineRevision(saved.revision ?? outlineRevision);
      setSavedTreeSig(JSON.stringify(tree));
      const confirmed = await confirmOutline(id, {
        word_length_mode: value.word_length_mode,
        segment_word_count: value.segment_word_count,
      });
      // 智能分配：等 Job 落叶字数并推进 WRITE 后再进正文
      if (confirmed.job_id) {
        setGenPhase('alloc');
        activeJobIdRef.current = confirmed.job_id;
        rememberJob('outline', id, confirmed.job_id);
        let job;
        try {
          job = await attachOutlineJob({ projectId: id, jobId: confirmed.job_id });
        } finally {
          activeJobIdRef.current = null;
          setGenPhase('idle');
        }
        if (job.status === 'cancelled') {
          message.info('已取消篇幅分配');
          return;
        }
        if (job.status !== 'succeeded') {
          message.error(job.error || '智能分配篇幅失败，请重试');
          return;
        }
        const source = (job.result as { result_source?: string } | null)?.result_source;
        if (source === 'heuristic_fallback') {
          message.warning('智能分配未命中模型，已按评分权重启发式落档');
        }
      }
      setWordLengthMode(value.word_length_mode);
      setSegmentWords(value.segment_word_count);
      setLengthOpen(false);
      navigate(`/bids/${id}/write`);
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '无法进入下一步';
      message.error(msg);
    } finally {
      setSaving(false);
    }
  };

  return {
    saving,
    lengthOpen,
    setLengthOpen,
    canBrowseWrite,
    onSave,
    onConfirmNext,
    onLengthConfirm,
  };
}
