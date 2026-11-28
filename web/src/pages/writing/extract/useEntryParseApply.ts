import { App } from 'antd';
import type { BoqItem, JobPublic, ParseResultPublic } from '../../../api/client';
import { coerceScoreItems } from '../../../utils/scoreItems';
import { EngineeringIndustry, type EngineeringIndustryType, guessBiz, guessSubtype } from './bizIndustry';
import { parseOverviewFacts } from './overviewFacts';
import { parseParseOverview } from './parseParseOverview';
import { readParsePreview } from './parsePreview';
import { readParseQuality } from './parseQuality';
import type { EntryDraft } from './useEntryDraft';

/** 把解析结果 / Job 中间预览回填到页面状态 */
export function useEntryParseApply(d: EntryDraft) {
  const { message } = App.useApp();
  const {
    setBizKey,
    setBizSubtype,
    setDetectedBiz,
    setDetectedSubtype,
    bizAutoRecognize,
    setTitle,
    setExtracted,
    setJobStatus,
    setParseQuality,
    setProjectParseStatus,
    setParseRevision,
    setOverviewFacts,
    setOverviewExtras,
    setParsePreview,
    setDarkAbsentNote,
    setManualDirty,
    setBasis,
    setOverview,
    setBoq,
    setBoqItems,
    setLots,
    setSelectedLotId,
    setLotLocked,
    setLotRules,
    setLotModalOpen,
    setLotPick,
    setTocText,
    setTechDirText,
    setExistingTocText,
    setPartBasisText,
    setScoreItems,
    setDarkCreate,
    setDarkLayout,
    setEditing,
  } = d;

  const applyParseResult = (
    result: ParseResultPublic,
    name: string,
    opts?: {
      preferExistingBiz?: boolean;
      existingBiz?: EngineeringIndustryType;
      silent?: boolean;
    },
  ) => {
    setParseRevision(result.revision ?? 1);
    const {
      summary,
      resultTitle,
      tocTitles,
      techDirTitles,
      existingTitles,
      apiBiz,
      apiSubtype,
      partBasisText,
      basisMode,
      lots: parsedLots,
      selectedLotId: sel,
      lotRules,
      resetLots,
    } = parseParseOverview(result.overview);
    const ovRaw = result.overview;
    const locked =
      ovRaw && typeof ovRaw === 'object' && !Array.isArray(ovRaw)
        ? Boolean((ovRaw as Record<string, unknown>).lot_locked)
        : false;
    setLotLocked(locked);

    if (partBasisText) {
      setPartBasisText(partBasisText);
    }
    // 有技术目录派生结果时默认走「按技术标目录要求」，避免默认展示含报价/商务的全部评分项
    if (basisMode === 'tech_dir' || (!basisMode && techDirTitles.length > 0)) {
      setBasis('按技术标目录要求');
    } else if (basisMode === 'existing') setBasis('按已有目录生成');
    else if (basisMode === 'part') setBasis('按分部分项');
    else if (basisMode === 'score') setBasis('按技术评分项');
    else if (techDirTitles.length > 0) setBasis('按技术标目录要求');
    else setBasis('按技术评分项');

    if (resetLots) {
      setLots([]);
      setSelectedLotId(null);
      setLotLocked(false);
      setLotRules('');
    } else {
      setLots(parsedLots);
      setSelectedLotId(sel);
      setLotRules(lotRules);
      if (parsedLots.length >= 2 && !sel) {
        setLotPick(parsedLots[0]?.id ?? null);
        setLotModalOpen(true);
      }
    }

    const fromApi = coerceScoreItems(result.scores);
    const hint = `${name}\n${summary}\n${resultTitle}`;
    const guessed = apiBiz || guessBiz(hint);
    const guessedSubtype =
      guessed === EngineeringIndustry.监理检测
        ? apiSubtype || guessSubtype(hint)
        : null;
    setDetectedBiz(guessed);
    setDetectedSubtype(guessedSubtype);

    if (opts?.preferExistingBiz && opts.existingBiz) {
      setBizKey(opts.existingBiz);
    } else if (bizAutoRecognize) {
      setBizKey(guessed);
      if (guessed === EngineeringIndustry.监理检测 && guessedSubtype) {
        setBizSubtype(guessedSubtype);
      }
    } else {
      // 关闭智能识别时：仅在空/「其他」时回填，不覆盖手选
      setBizKey((prev) => (!prev || prev === EngineeringIndustry.其他 ? guessed : prev));
    }
    setTitle((t) => {
      if (t.trim() && t.trim() !== '未命名方案') return t;
      return resultTitle || name.replace(/\.[^.]+$/, '') || '未命名方案';
    });
    // 只展示 API 实抽结果；空则留空，由用户补录（不再灌 seed）
    setOverview(summary);
    setOverviewFacts(parseOverviewFacts(result.overview));
    {
      const ov =
        result.overview && typeof result.overview === 'object'
          ? (result.overview as Record<string, unknown>)
          : {};
      setOverviewExtras({
        missing_fields: Array.isArray(ov.missing_fields)
          ? (ov.missing_fields as string[])
          : undefined,
        summary_source: typeof ov.summary_source === 'string' ? ov.summary_source : undefined,
        procurement_scope: ov.procurement_scope,
      });
    }
    const qualitySnap = readParseQuality(result);
    setParseQuality(qualitySnap);
    if (qualitySnap.completeness === 'partial') {
      setProjectParseStatus('partial');
    }
    const q = result.quality;
    if (q && typeof q === 'object') {
      const darkStatus = (q as Record<string, unknown>).dark_status;
      const darkNote = (q as Record<string, unknown>).dark_note;
      if (darkStatus === 'absent' && typeof darkNote === 'string') {
        setDarkAbsentNote(darkNote);
      } else {
        setDarkAbsentNote(null);
      }
    }
    setTocText(tocTitles.length ? tocTitles.join('\n') : '');
    setTechDirText(techDirTitles.length ? techDirTitles.join('\n') : '');
    if (existingTitles.length) {
      setExistingTocText(existingTitles.join('\n'));
    }
    setBoq(typeof result.boq === 'string' ? result.boq : '');
    const items = Array.isArray(result.boq_items) ? (result.boq_items as BoqItem[]) : [];
    setBoqItems(items);
    setScoreItems(fromApi);
    setManualDirty(false);
    setDarkCreate('');
    setDarkLayout('');
    setExtracted(true);
    setEditing('overview');

    if (!opts?.silent) {
      if (!summary.trim() && fromApi.length === 0) {
        message.info('解析未抽到概况/评分项，请手动补录或改用 Markdown 后重新解析');
      } else if (fromApi.length === 0) {
        message.info('暂未抽到评分项，可在「按技术评分项」中手动补录');
      }
    }
  };

  /** Job 中间 parse_preview → 模块先完成先展示 */
  const applyJobPreview = (job: JobPublic) => {
    const preview = readParsePreview(job.result);
    if (!preview) return;
    setParsePreview(preview);
    setJobStatus(job.status);
    if (preview.overview_summary) {
      setOverview(preview.overview_summary);
      if (preview.overview_facts) {
        setOverviewFacts(parseOverviewFacts({ facts: preview.overview_facts }));
      }
      setExtracted(true);
    }
    if (preview.scores) {
      setScoreItems(coerceScoreItems(preview.scores));
      setExtracted(true);
    }
    if (preview.tech_dir?.length) {
      setTechDirText(preview.tech_dir.join('\n'));
    }
    if (preview.boq_items && Array.isArray(preview.boq_items) && preview.boq_items.length) {
      setBoqItems(preview.boq_items as BoqItem[]);
    } else if (typeof preview.boq === 'string' && preview.boq.trim()) {
      setBoq(preview.boq);
    }
    const dark = preview.modules?.dark;
    if (dark?.status === 'absent' && dark.note) {
      setDarkAbsentNote(dark.note);
    }
  };

  return { applyParseResult, applyJobPreview };
}
