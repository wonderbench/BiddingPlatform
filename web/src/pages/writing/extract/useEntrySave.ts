import { App } from 'antd';
import { useNavigate } from 'react-router-dom';
import { ApiError, confirmParseResult, patchParseResult, updateProject } from '../../../api/client';
import { buildAckPayload, resolveRequiredAcknowledgements } from '../parseConfirmAck';
import { EngineeringIndustry } from './bizIndustry';
import { buildOverviewPayload, buildScoresPayload } from './entryPayload';
import type { EntryDraft } from './useEntryDraft';

/** 保存补录与「生成项目规划」门禁（含解析确认二次确认） */
export function useEntrySave(d: EntryDraft, openLotModal: (reselect: boolean) => void) {
  const navigate = useNavigate();
  const { message, modal } = App.useApp();
  const {
    routeId,
    projectId,
    bizKey,
    bizSubtype,
    bizDetail,
    title,
    extracted,
    setExtracted,
    jobStatus,
    setJobStatus,
    setParseError,
    parseRevision,
    setParseRevision,
    setSavingManual,
    setManualDirty,
    overview,
    boq,
    lots,
    selectedLotId,
    scoreItems,
  } = d;

  const saveManualPatch = async () => {
    const id = projectId || routeId;
    if (!id) {
      message.error('项目尚未创建完成');
      return;
    }
    if (!overview.trim()) {
      message.error('请至少填写工程概况');
      return;
    }
    setSavingManual(true);
    try {
      const scoresPayload = buildScoresPayload(scoreItems);
      const saved = await patchParseResult(id, {
        overview: buildOverviewPayload(d),
        scores: scoresPayload,
        boq: boq.trim() || null,
        // 仅手工/失败/未解析路径可写 markdown_text；partial 与 MinerU 成功不得覆盖正式 MD
        ...((jobStatus === 'manual' || jobStatus === 'failed' || jobStatus == null)
          ? { markdown_text: overview.trim() }
          : {}),
        expected_revision: parseRevision,
      });
      setParseRevision(saved.revision ?? parseRevision);
      setManualDirty(false);
      setExtracted(true);
      setParseError(null);
      if (jobStatus === 'manual' || jobStatus === 'failed' || jobStatus == null) {
        setJobStatus('manual');
      }
      message.success(
        jobStatus === 'succeeded' || jobStatus === 'partial' ? '已保存结构补录' : '已保存手动补录',
      );
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '保存失败';
      message.error(msg);
    } finally {
      setSavingManual(false);
    }
  };

  const goNext = async () => {
    if (!bizKey) {
      message.error('请选择方案类型');
      return;
    }
    if (bizKey === EngineeringIndustry.其他 && !bizDetail.trim()) {
      message.error('选择「其他」时须填写具体类别');
      return;
    }
    if (bizKey === EngineeringIndustry.监理检测 && !bizSubtype) {
      message.error('选择「监理检测」时须确认子型');
      return;
    }
    if (!title.trim()) {
      message.error('请填写方案名称');
      return;
    }
    if (!extracted || !overview.trim()) {
      message.error('请先完成解析或手动补录工程概况');
      return;
    }
    if (lots.length >= 2 && !selectedLotId) {
      message.warning('请先完成分包选择（多标段项目）');
      openLotModal(false);
      return;
    }
    const id = projectId || routeId;
    if (!id) {
      message.error('项目尚未创建完成，请稍后重试');
      return;
    }
    const scoresPayload = buildScoresPayload(scoreItems);
    try {
      await updateProject(id, {
        title: title.trim(),
        biz_type: bizKey,
        biz_subtype:
          bizKey === EngineeringIndustry.监理检测 ? bizSubtype || null : null,
        biz_detail:
          bizKey === EngineeringIndustry.其他 ? bizDetail.trim() || null : null,
      });
      // 进入下一步前落盘概况/评分/清单；不改 markdown/source（由服务端维护）
      const saved = await patchParseResult(id, {
        overview: buildOverviewPayload(d),
        scores: scoresPayload,
        boq: boq.trim() || null,
        expected_revision: parseRevision,
      });
      setParseRevision(saved.revision ?? parseRevision);
      setManualDirty(false);
      try {
        await confirmParseResult(id);
      } catch (err) {
        const required = resolveRequiredAcknowledgements(err);
        if (err instanceof ApiError && required.length > 0) {
          const needEmpty = required.includes('empty_scores');
          const needLow = required.includes('low_confidence');
          const ok = await new Promise<boolean>((resolve) => {
            modal.confirm({
              title: needEmpty && needLow ? '须确认空评分与低置信否决项' : needEmpty ? '评分标准为空' : '存在低置信废标/否决项',
              content: [
                needEmpty ? '评分标准为空，确认按自建目录写作？' : null,
                needLow ? '部分废标/否决条款置信度较低，请确认已人工核对。' : null,
                '系统将记录此次确认。',
              ]
                .filter(Boolean)
                .join(''),
              okText: '确认继续',
              cancelText: '返回补录',
              onOk: () => resolve(true),
              onCancel: () => resolve(false),
            });
          });
          if (!ok) return;
          await confirmParseResult(id, buildAckPayload(required));
        } else {
          throw err;
        }
      }
      navigate(`/bids/${id}/plan`);
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '保存项目失败';
      message.error(msg);
    }
  };

  return { saveManualPatch, goNext };
}
