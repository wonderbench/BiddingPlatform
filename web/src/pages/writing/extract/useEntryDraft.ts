import { useMemo, useRef, useState } from 'react';
import type { BoqItem, LotOption } from '../../../api/client';
import { useAppSider } from '../../../contexts/useAppSider';
import { formatScoreItemsText, parseScoreTextToItems, type ScoreItem } from '../../../utils/scoreItems';
import { EngineeringIndustry, type EngineeringIndustryType, type SupervisionTestingSubtypeType } from './bizIndustry';
import { type BasisMode, basisModes, boqEmptyHint, existingTocHint, techDirEmptyHint } from './entryOptions';
import type { OverviewFacts } from './overviewFacts';
import type { ParsePreview } from './parsePreview';
import type { ParsedQualitySnapshot } from './parseQuality';
import { parseProcurementScope } from './procurementScope';

/** 第①步页面状态：解析结果、补录编辑、标段、右侧编辑区，以及由它们派生的展示值 */
export function useEntryDraft(routeId: string | undefined) {
  const [projectId, setProjectId] = useState<string | undefined>(routeId);
  const [creating, setCreating] = useState(false);
  const [createReady, setCreateReady] = useState(Boolean(routeId));
  const createLockRef = useRef(false);
  const [extractMode, setExtractMode] = useState<'light' | 'quality'>('quality');
  const [model, setModel] = useState<'standard' | 'flagship' | 'expert'>('standard');
  /** 服务配置默认收起，减少首屏噪音 */
  const [svcConfigOpen, setSvcConfigOpen] = useState(false);
  const [bizKey, setBizKey] = useState<EngineeringIndustryType | ''>('');
  const [bizSubtype, setBizSubtype] = useState<SupervisionTestingSubtypeType | ''>('');
  const [bizDetail, setBizDetail] = useState('');
  /** 系统建议（detected_*），仅展示，不静默覆盖手选 */
  const [detectedBiz, setDetectedBiz] = useState<EngineeringIndustryType | null>(null);
  const [detectedSubtype, setDetectedSubtype] = useState<SupervisionTestingSubtypeType | null>(
    null,
  );
  /** 开：解析/开关时用关键词启发式写方案类型；关：保留用户手选 */
  const [bizAutoRecognize, setBizAutoRecognize] = useState(true);
  const [title, setTitle] = useState('');
  const [knowledgeIds, setKnowledgeIds] = useState<string[]>([]);
  const [fileName, setFileName] = useState('');
  const [sourceKind, setSourceKind] = useState<'original' | 'md' | null>(null);
  const [sourceFileId, setSourceFileId] = useState<string | null>(null);
  const [recognizing, setRecognizing] = useState(false);
  const [extracted, setExtracted] = useState(false);
  const [jobStatus, setJobStatus] = useState<string | null>(null);
  const [parseError, setParseError] = useState<string | null>(null);
  const [parseQuality, setParseQuality] = useState<ParsedQualitySnapshot>({
    completeness: null,
    completenessReasons: [],
    scoreCount: null,
    overviewRegionChars: null,
  });
  const [projectParseStatus, setProjectParseStatus] = useState<string | null>(null);
  const [parseRevision, setParseRevision] = useState(1);
  const [lastParseTier, setLastParseTier] = useState<'light' | 'quality' | null>(null);
  const [overviewFacts, setOverviewFacts] = useState<OverviewFacts | null>(null);
  const [overviewExtras, setOverviewExtras] = useState<{
    missing_fields?: string[];
    summary_source?: string;
    procurement_scope?: unknown;
  }>({});
  const [parsePreview, setParsePreview] = useState<ParsePreview | null>(null);
  const [darkAbsentNote, setDarkAbsentNote] = useState<string | null>(null);
  const boqAttachInputRef = useRef<HTMLInputElement>(null);
  const [savingManual, setSavingManual] = useState(false);
  /** 概况/评分/清单有尚未落盘的人工编辑（解析结果回填或保存补录后清零） */
  const [manualDirty, setManualDirty] = useState(false);

  // 已有项目：同步 routeId；新建页不自动 POST，避免 StrictMode/误入产生孤儿项目
  // 渲染期随 routeId 变化同步，避免 effect 内同步 setState
  const [prevRouteId, setPrevRouteId] = useState(routeId);
  if (routeId !== prevRouteId) {
    setPrevRouteId(routeId);
    if (routeId) {
      setProjectId(routeId);
      setCreateReady(true);
      setCreating(false);
    }
  }

  const [basis, setBasis] = useState<BasisMode>(basisModes[0]);
  const [overview, setOverview] = useState('');
  const [boq, setBoq] = useState('');
  const [boqItems, setBoqItems] = useState<BoqItem[]>([]);
  /** 多标段识别结果与用户选择（overview.lots / selected_lot_id） */
  const [lots, setLots] = useState<LotOption[]>([]);
  const [selectedLotId, setSelectedLotId] = useState<string | null>(null);
  const [lotLocked, setLotLocked] = useState(false);
  const [lotRules, setLotRules] = useState('');
  const [lotModalOpen, setLotModalOpen] = useState(false);
  const [lotPick, setLotPick] = useState<string | null>(null);
  /** 招文总目录（overview.toc）：对照用，不直接充当「技术标目录要求」 */
  const [tocText, setTocText] = useState('');
  /** 技术标目录模板要求（overview.tech_dir） */
  const [techDirText, setTechDirText] = useState('');
  /** 用户粘贴的已有目录：「按已有目录生成」 */
  const [existingTocText, setExistingTocText] = useState('');
  /** 分部分项目录草稿（P2 壳；可手改，默认展示清单） */
  const [partBasisText, setPartBasisText] = useState('');
  const [existingTocModalOpen, setExistingTocModalOpen] = useState(false);
  const [existingTocPaste, setExistingTocPaste] = useState('');
  const [existingTocExtracting, setExistingTocExtracting] = useState(false);
  const [scoreItems, setScoreItems] = useState<ScoreItem[]>([]);
  const [darkCreate, setDarkCreate] = useState('');
  const [darkLayout, setDarkLayout] = useState('');
  const [editing, setEditing] = useState<
    'overview' | 'boq' | 'basis' | 'darkCreate' | 'darkLayout' | null
  >(null);
  /** 侧栏展开铺满写标主区；展开时收起左侧菜单 */
  const [asideExpanded, setAsideExpanded] = useState(false);
  const siderPrevCollapsedRef = useRef<boolean | null>(null);
  const { collapsed: siderCollapsed, setCollapsed: setSiderCollapsed } = useAppSider();

  const exitAsideExpand = () => {
    setAsideExpanded(false);
    if (siderPrevCollapsedRef.current !== null) {
      setSiderCollapsed(siderPrevCollapsedRef.current);
      siderPrevCollapsedRef.current = null;
    }
  };

  const enterAsideExpand = () => {
    if (!asideExpanded) {
      siderPrevCollapsedRef.current = siderCollapsed;
      setSiderCollapsed(true);
    }
    setAsideExpanded(true);
  };

  const closeAside = () => {
    exitAsideExpand();
    setEditing(null);
  };

  const scoreText = useMemo(() => formatScoreItemsText(scoreItems), [scoreItems]);

  const selectedLot = useMemo(
    () => lots.find((l) => l.id === selectedLotId) || null,
    [lots, selectedLotId],
  );

  /** L2：按所选标段的 attachment 过滤清单；未选或多标未选则展示全量 */
  const displayedBoqItems = useMemo(() => {
    const att = selectedLot?.attachment;
    if (!att || lots.length < 2) return boqItems;
    const filtered = boqItems.filter((it) => it.attachment === att);
    return filtered.length ? filtered : boqItems;
  }, [boqItems, selectedLot, lots.length]);

  const procurementScope = useMemo(
    () => parseProcurementScope(overviewExtras.procurement_scope),
    [overviewExtras.procurement_scope],
  );
  // 服务类以采购需求为主；工程类有清单时优先清单，无清单才展示采购需求
  const showProcurementAsPrimary =
    bizKey === EngineeringIndustry.监理检测
      ? procurementScope.items.length > 0 && displayedBoqItems.length === 0
      : !displayedBoqItems.length && !boq.trim() && procurementScope.items.length > 0;

  const basisBody = useMemo(() => {
    switch (basis) {
      case '按技术评分项':
        return scoreText;
      case '按技术标目录要求':
        return techDirText.trim() ? techDirText : techDirEmptyHint;
      case '按已有目录生成':
        return existingTocText.trim() ? existingTocText : existingTocHint;
      case '按分部分项':
        if (partBasisText.trim()) return partBasisText;
        if (displayedBoqItems.length) {
          return displayedBoqItems
            .slice(0, 80)
            .map((it) => {
              const g = it.group ? `[${it.group}] ` : '';
              return `${g}${it.seq || ''} ${it.name || ''} ${it.unit || ''} ${it.qty || ''}`.trim();
            })
            .join('\n');
        }
        return boq.trim() ? `依据工程量清单生成分部分项目录：\n${boq}` : boqEmptyHint;
      default:
        return scoreText;
    }
  }, [basis, scoreText, techDirText, existingTocText, partBasisText, boq, displayedBoqItems]);

  /** 右侧编辑区：不把空态提示文案当作可保存正文 */
  const basisEditorValue = useMemo(() => {
    switch (basis) {
      case '按技术评分项':
        return scoreText;
      case '按技术标目录要求':
        return techDirText;
      case '按已有目录生成':
        return existingTocText;
      case '按分部分项':
        if (partBasisText.trim()) return partBasisText;
        if (displayedBoqItems.length) {
          return displayedBoqItems
            .slice(0, 80)
            .map((it) => {
              const g = it.group ? `[${it.group}] ` : '';
              return `${g}${it.seq || ''} ${it.name || ''} ${it.unit || ''} ${it.qty || ''}`.trim();
            })
            .join('\n');
        }
        return boq.trim() ? `依据工程量清单生成分部分项目录：\n${boq}` : '';
      default:
        return scoreText;
    }
  }, [basis, scoreText, techDirText, existingTocText, partBasisText, boq, displayedBoqItems]);

  const editorValue = useMemo(() => {
    if (editing === 'overview') return overview;
    if (editing === 'boq') return boq;
    if (editing === 'basis') return basisEditorValue;
    if (editing === 'darkCreate') return darkCreate;
    if (editing === 'darkLayout') return darkLayout;
    return '';
  }, [editing, overview, boq, basisEditorValue, darkCreate, darkLayout]);

  const editorTitle = useMemo(() => {
    if (editing === 'overview') return '工程概况';
    if (editing === 'boq') {
      return showProcurementAsPrimary ? '采购需求 / 服务内容' : '工程量清单';
    }
    if (editing === 'basis') return basis;
    if (editing === 'darkCreate') return '暗标创作要求';
    if (editing === 'darkLayout') return '暗标排版要求';
    return '';
  }, [editing, basis, showProcurementAsPrimary]);

  const editingScoreTable = editing === 'basis' && basis === '按技术评分项';

  const editScoreItems: typeof setScoreItems = (updater) => {
    setManualDirty(true);
    setScoreItems(updater);
  };

  const setEditorValue = (v: string) => {
    setManualDirty(true);
    if (editing === 'overview') setOverview(v);
    else if (editing === 'boq') setBoq(v);
    else if (editing === 'basis') {
      if (basis === '按技术评分项') {
        setScoreItems(parseScoreTextToItems(v));
      } else if (basis === '按技术标目录要求') {
        setTechDirText(v);
      } else if (basis === '按已有目录生成') {
        setExistingTocText(v);
      } else if (basis === '按分部分项') {
        setPartBasisText(v);
      }
    } else if (editing === 'darkCreate') setDarkCreate(v);
    else if (editing === 'darkLayout') setDarkLayout(v);
  };

  return {
    routeId,
    projectId,
    setProjectId,
    creating,
    setCreating,
    createReady,
    setCreateReady,
    createLockRef,
    extractMode,
    setExtractMode,
    model,
    setModel,
    svcConfigOpen,
    setSvcConfigOpen,
    bizKey,
    setBizKey,
    bizSubtype,
    setBizSubtype,
    bizDetail,
    setBizDetail,
    detectedBiz,
    setDetectedBiz,
    detectedSubtype,
    setDetectedSubtype,
    bizAutoRecognize,
    setBizAutoRecognize,
    title,
    setTitle,
    knowledgeIds,
    setKnowledgeIds,
    fileName,
    setFileName,
    sourceKind,
    setSourceKind,
    sourceFileId,
    setSourceFileId,
    recognizing,
    setRecognizing,
    extracted,
    setExtracted,
    jobStatus,
    setJobStatus,
    parseError,
    setParseError,
    parseQuality,
    setParseQuality,
    projectParseStatus,
    setProjectParseStatus,
    parseRevision,
    setParseRevision,
    lastParseTier,
    setLastParseTier,
    overviewFacts,
    setOverviewFacts,
    overviewExtras,
    setOverviewExtras,
    parsePreview,
    setParsePreview,
    darkAbsentNote,
    setDarkAbsentNote,
    boqAttachInputRef,
    savingManual,
    setSavingManual,
    manualDirty,
    setManualDirty,
    basis,
    setBasis,
    overview,
    setOverview,
    boq,
    setBoq,
    boqItems,
    setBoqItems,
    lots,
    setLots,
    selectedLotId,
    setSelectedLotId,
    lotLocked,
    setLotLocked,
    lotRules,
    setLotRules,
    lotModalOpen,
    setLotModalOpen,
    lotPick,
    setLotPick,
    tocText,
    setTocText,
    techDirText,
    setTechDirText,
    existingTocText,
    setExistingTocText,
    partBasisText,
    setPartBasisText,
    existingTocModalOpen,
    setExistingTocModalOpen,
    existingTocPaste,
    setExistingTocPaste,
    existingTocExtracting,
    setExistingTocExtracting,
    scoreItems,
    setScoreItems,
    darkCreate,
    setDarkCreate,
    darkLayout,
    setDarkLayout,
    editing,
    setEditing,
    asideExpanded,
    exitAsideExpand,
    enterAsideExpand,
    closeAside,
    scoreText,
    selectedLot,
    displayedBoqItems,
    procurementScope,
    showProcurementAsPrimary,
    basisBody,
    basisEditorValue,
    editorValue,
    editorTitle,
    editingScoreTable,
    editScoreItems,
    setEditorValue,
  };
}

export type EntryDraft = ReturnType<typeof useEntryDraft>;
