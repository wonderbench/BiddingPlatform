import {
  CheckOutlined,
  CompressOutlined,
  DeleteOutlined,
  DownOutlined,
  ExpandOutlined,
  EyeOutlined,
  FileSearchOutlined,
  FileWordOutlined,
  InboxOutlined,
  ReloadOutlined,
  UploadOutlined,
} from '@ant-design/icons';
import { Alert, App, Button, Dropdown, Input, InputNumber, Modal, Popconfirm, Radio, Space, Switch, Table, Upload, Tooltip } from 'antd';
import { useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { useUnsavedGuard } from '../../hooks/useUnsavedGuard';
import { useAppSider } from '../../contexts/AppSiderContext';
import {
  ApiError,
  confirmParseResult,
  createProject,
  fetchProject,
  getParseResult,
  listProjectActiveJobs,
  listProjectSources,
  patchParseResult,
  waitJobTerminal,
  reExtractParseStructure,
  formatExistingToc,
  startProjectParse,
  updateProject,
  uploadProjectSource,
  type ParseResultPublic,
  type BoqItem,
  type LotOption,
  type JobPublic,
} from '../../api/client';
import { SectionBar, WritingFooterBar, WritingShell } from '../../layouts/WritingShell';
import {
  bizOptions,
  coerceBizKey,
  coerceSubtype,
  EngineeringIndustry,
  guessBiz,
  guessSubtype,
  subtypeOptions,
  type EngineeringIndustryType,
  type SupervisionTestingSubtypeType,
} from './extract/bizIndustry';
import {
  basisModes,
  boqEmptyHint,
  boqEmptyHintForBiz,
  existingTocHint,
  extractModes,
  modelOptions,
  partBasisHint,
  techDirEmptyHint,
  type BasisMode,
} from './extract/entryOptions';
import { EntryKnowledgeSelect } from './extract/EntryKnowledgeSelect';
import { OverviewFactsList } from './extract/OverviewFactsList';
import { ProcurementScopeList } from './extract/ProcurementScopeList';
import { parseProcurementScope } from './extract/procurementScope';
import { parseOverviewFacts, type OverviewFacts } from './extract/overviewFacts';
import { boqAttachmentAccept, readBoqAttachmentText } from './extract/boqAttachment';
import {
  buildParseBanner,
  readParseQuality,
  type ParsedQualitySnapshot,
} from './extract/parseQuality';
import { ParseModulesBar } from './extract/ParseModulesBar';
import {
  PARSE_JOB_TYPES,
  readParsePreview,
  type ParsePreview,
} from './extract/parsePreview';
import { parseParseOverview } from './extract/parseParseOverview';
import { preserveWritingMainScroll } from './extract/preserveWritingMainScroll';
import { WritingCreatePipeline } from './WritingCreatePipeline';
import { useWritingReachedStep } from './useWritingReachedStep';
import createStyles from './WritingEntryCreate.module.css';
import {
  coerceScoreItems,
  emptyScoreItem,
  formatScoreItemsText,
  parseScoreTextToItems,
  type ScoreItem,
} from '../../utils/scoreItems';

/** 第①步：提取基础信息（服务配置 / 招文 / 类型 / 名称 + 项目信息） */
export function WritingEntryPage() {
  const navigate = useNavigate();
  const { id: routeId } = useParams();
  const { message, modal } = App.useApp();
  const [projectId, setProjectId] = useState<string | undefined>(routeId);
  const bidId = projectId || routeId || 'new';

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
  const reachedStep = useWritingReachedStep(projectId || routeId);
  useUnsavedGuard(manualDirty && !recognizing && !savingManual && !creating, {
    message: '工程概况/评分/清单的补录内容尚未保存，离开后将丢失。',
  });

  // 已有项目：同步 routeId；新建页不自动 POST，避免 StrictMode/误入产生孤儿项目
  useEffect(() => {
    if (routeId) {
      setProjectId(routeId);
      setCreateReady(true);
      setCreating(false);
    }
  }, [routeId]);

  const onCreateProject = async () => {
    if (createLockRef.current || routeId) return;
    if (!bizKey) {
      message.error('请选择工程类别');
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
    createLockRef.current = true;
    setCreating(true);
    try {
      const project = await createProject({
        title: title.trim() || '未命名方案',
        biz_type: bizKey,
        biz_subtype:
          bizKey === EngineeringIndustry.监理检测 ? bizSubtype || null : null,
        biz_detail:
          bizKey === EngineeringIndustry.其他 ? bizDetail.trim() || null : null,
      });
      setProjectId(project.id);
      setTitle(project.title);
      setBizKey((coerceBizKey(project.biz_type) || EngineeringIndustry.其他) as EngineeringIndustryType);
      setBizSubtype(coerceSubtype(project.biz_subtype) || '');
      setBizDetail(project.biz_detail || '');
      setCreateReady(true);
      navigate(`/bids/${project.id}/extract`, { replace: true });
    } catch (err) {
      createLockRef.current = false;
      const msg = err instanceof ApiError ? err.message : '创建项目失败';
      message.error(msg);
    } finally {
      setCreating(false);
    }
  };


  // 已有项目：回填标题/类型；并恢复源文件与解析结果（避免切页丢失）
  useEffect(() => {
    const id = projectId || routeId;
    if (!id) return;
    let cancelled = false;
    (async () => {
      try {
        const [project, sources] = await Promise.all([
          fetchProject(id),
          listProjectSources(id),
        ]);
        if (cancelled) return;
        setTitle((t) => t || project.title);
        setBizKey((prev) => prev || coerceBizKey(project.biz_type) || '');
        setBizSubtype((prev) => prev || coerceSubtype(project.biz_subtype) || '');
        setBizDetail((prev) => prev || project.biz_detail || '');
        setKnowledgeIds(project.knowledge_ids ?? []);
        setProjectParseStatus(project.parse_status ?? null);

        const primary =
          sources.find((s) => s.kind === 'original') ||
          sources.find((s) => s.kind === 'md') ||
          sources[0];
        if (primary) {
          setSourceFileId(primary.id);
          setFileName(primary.original_name);
          setSourceKind(primary.kind === 'md' ? 'md' : 'original');
        }

        try {
          const result = await getParseResult(id);
          if (cancelled) return;
          const existingBiz = coerceBizKey(project.biz_type) || undefined;
          applyParseResult(result, primary?.original_name || project.title, {
            preferExistingBiz: Boolean(existingBiz && existingBiz !== EngineeringIndustry.其他),
            existingBiz,
            silent: true,
          });
          if (
            project.parse_status === 'succeeded' ||
            project.parse_status === 'manual' ||
            project.parse_status === 'partial'
          ) {
            setJobStatus(project.parse_status);
          } else if (project.parse_status === 'running' || project.parse_status === 'pending') {
            setJobStatus(project.parse_status);
          } else if (result) {
            const q = readParseQuality(result);
            setJobStatus(q.completeness === 'partial' ? 'partial' : 'succeeded');
          }
        } catch (err) {
          // 40430：尚无解析结果，仅保留已上传源文件
          if (!(err instanceof ApiError && err.code === 40430)) {
            /* 非阻断 */
          }
        }

        // 刷新续接：挂接进行中的解析 Job，继续收模块 preview
        try {
          const active = await listProjectActiveJobs(id);
          if (cancelled) return;
          const parseJob = (active.items || []).find((j) => PARSE_JOB_TYPES.has(j.type));
          if (parseJob) {
            setRecognizing(true);
            setJobStatus(parseJob.status);
            applyJobPreview(parseJob);
            const job = await waitJobTerminal(parseJob.id, {
              timeoutMs: 12 * 60 * 1000,
              onUpdate: (j) => {
                if (!cancelled) applyJobPreview(j);
              },
            });
            if (cancelled) return;
            await finishParseJob(
              job,
              primary?.original_name || project.title || '招标文件',
              'quality',
            );
            setRecognizing(false);
          }
        } catch {
          if (!cancelled) setRecognizing(false);
        }
      } catch {
        // 非阻断：页面仍可继续上传/补录
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [projectId, routeId]);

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

  const finishParseJob = async (
    job: JobPublic,
    displayName: string,
    tier: 'light' | 'quality',
  ) => {
    setJobStatus(job.status);
    if (job.status === 'failed') {
      const err =
        job.error ||
        '解析失败。可改用 Markdown 上传或下方手动补录，不会堵死流程。';
      setParseError(err);
      message.warning(err);
      return;
    }
    const id = projectId || routeId;
    if (!id) return;
    const result = await getParseResult(id);
    applyParseResult(result, displayName);
    setLastParseTier(tier);
    setParsePreview(readParsePreview(job.result));
    const q = readParseQuality(result);
    if (q.completeness === 'partial') {
      setJobStatus('partial');
      setProjectParseStatus('partial');
      message.warning(
        q.completenessReasons.length
          ? `解析部分完成：${q.completenessReasons.join('；')}`
          : '解析部分完成，请核验概况与评分后继续',
      );
    } else {
      setProjectParseStatus('succeeded');
      message.success(tier === 'light' ? '结构重抽完成' : '解析完成');
    }
  };

  const runParse = async (opts: {
    kind: 'original' | 'md';
    sourceId: string;
    displayName: string;
  }) => {
    const id = projectId || routeId;
    if (!id) {
      message.error('项目尚未创建完成，请稍后重试');
      return;
    }
    if (!opts.sourceId) {
      message.warning('请先上传招标文件');
      return;
    }
    setRecognizing(true);
    setParseError(null);
    setJobStatus('pending');
    setParsePreview(null);
    setExtracted(false);
    try {
      const mode = opts.kind === 'md' ? 'markdown' : 'mineru';
      const started = await startProjectParse(id, {
        mode,
        source_file_id: opts.sourceId,
        quality_tier: extractMode,
        model_tier: model,
      });
      setJobStatus(started.parse_status || 'running');
      const job = await waitJobTerminal(started.job_id, {
        timeoutMs: 12 * 60 * 1000,
        onUpdate: applyJobPreview,
      });
      await finishParseJob(job, opts.displayName, extractMode);
    } catch (err) {
      // 业务失败才标 failed；传输层异常保留 pending/running，便于重试
      const msg = err instanceof ApiError ? err.message : '服务暂不可用，请检查本地 API';
      setParseError(msg);
      if (err instanceof ApiError) {
        setJobStatus('failed');
      }
      message.error(msg);
    } finally {
      setRecognizing(false);
    }
  };

  const startOrRetryParse = () => {
    if (!sourceFileId || !sourceKind) {
      message.warning('请先上传招标文件或 Markdown');
      return;
    }
    void runParse({
      kind: sourceKind,
      sourceId: sourceFileId,
      displayName: fileName || '招标文件',
    });
  };

  /** 复用已落盘 MD 重抽；默认 light；quality 整理概况；refreshScores 重抽评分 */
  const runReExtractStructure = async (opts?: {
    refreshScores?: boolean;
    qualityTier?: 'light' | 'quality';
  }) => {
    const id = projectId || routeId;
    if (!id) {
      message.error('项目尚未创建完成，请稍后重试');
      return;
    }
    const refreshScores = Boolean(opts?.refreshScores);
    const qualityTier = opts?.qualityTier ?? 'light';
    setRecognizing(true);
    setParseError(null);
    setJobStatus('pending');
    setParsePreview(null);
    try {
      const started = await reExtractParseStructure(id, {
        ...(refreshScores
          ? { refresh_scores: true, model_tier: model }
          : { quality_tier: qualityTier, model_tier: model }),
      });
      setJobStatus(started.parse_status || 'running');
      const job = await waitJobTerminal(started.job_id, {
        timeoutMs: refreshScores || qualityTier === 'quality' ? 5 * 60 * 1000 : 2 * 60 * 1000,
        onUpdate: applyJobPreview,
      });
      if (job.status === 'failed') {
        const err = job.error || '重抽结构失败';
        setParseError(err);
        message.warning(err);
        return;
      }
      const result = await getParseResult(id);
      applyParseResult(result, fileName || title || '招标文件');
      setLastParseTier(refreshScores ? 'quality' : qualityTier);
      setParsePreview(readParsePreview(job.result));
      const q = readParseQuality(result);
      if (q.completeness === 'partial') {
        setJobStatus('partial');
        setProjectParseStatus('partial');
        message.warning(
          q.completenessReasons.length
            ? `重抽部分完成：${q.completenessReasons.join('；')}`
            : '重抽部分完成，请核验后继续',
        );
      } else {
        setProjectParseStatus('succeeded');
        message.success(
          refreshScores
            ? '已重抽评分项（调用模型）'
            : qualityTier === 'quality'
              ? '已重抽概况与结构'
              : '已重抽目录与清单',
        );
      }
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '服务暂不可用，请检查本地 API';
      setParseError(msg);
      if (err instanceof ApiError) {
        setJobStatus('failed');
      }
      message.error(msg);
    } finally {
      setRecognizing(false);
    }
  };

  const confirmRefreshScores = () => {
    modal.confirm({
      title: '重抽评分（调用 LLM）',
      content:
        '将按当前模型档调用大模型重新抽取评分项，并覆盖现有评分。会消耗 Token 额度；概况与目录/清单会保留（目录/清单仍会轻量重抽）。是否继续？',
      okText: '确认重抽评分',
      cancelText: '取消',
      onOk: () => runReExtractStructure({ refreshScores: true }),
    });
  };

  const onUpload = (file: File) => {
    if (file.size > 200 * 1024 * 1024) {
      message.error('单文件最大 200MB');
      return Upload.LIST_IGNORE;
    }
    const id = projectId || routeId;
    if (!id) {
      message.error('项目尚未创建完成，请稍后重试');
      return Upload.LIST_IGNORE;
    }
    const ext = file.name.toLowerCase().split('.').pop() || '';
    const kind: 'original' | 'md' =
      ext === 'md' || ext === 'markdown' || ext === 'txt' ? 'md' : 'original';
    setFileName(file.name);
    setSourceKind(kind);
    setSourceFileId(null);
    setExtracted(false);
    setParseError(null);
    setJobStatus(null);
    void (async () => {
      try {
        const uploaded = await uploadProjectSource(id, kind, file);
        setSourceFileId(uploaded.id);
        setSourceKind(kind);
        setFileName(uploaded.original_name);
        // 上传仅落盘，不自动解析；可用文件名先猜类型
        setBizKey((prev) =>
          !prev || prev === EngineeringIndustry.其他
            ? guessBiz(uploaded.original_name)
            : prev,
        );
        message.success('文件已上传，请点击「开始解析」');
      } catch (err) {
        const msg = err instanceof ApiError ? err.message : '上传失败';
        message.error(msg);
        setFileName('');
        setSourceKind(null);
      }
    })();
    return false;
  };

  const runRecognize = () => {
    if (!fileName && !overview.trim()) {
      message.warning('请先上传招标文件或完成解析');
      return;
    }
    const hint = `${fileName}\n${overview}\n${title}`;
    const guessed = guessBiz(hint);
    const nextSubtype =
      guessed === EngineeringIndustry.监理检测 ? guessSubtype(hint) : '';
    setDetectedBiz(guessed);
    setDetectedSubtype(nextSubtype || null);
    setBizKey(guessed);
    setBizSubtype(nextSubtype);
    const id = projectId || routeId;
    if (id) {
      void updateProject(id, {
        biz_type: guessed,
        biz_subtype: guessed === EngineeringIndustry.监理检测 ? nextSubtype || null : null,
        biz_detail: guessed === EngineeringIndustry.其他 ? bizDetail.trim() || null : null,
      }).catch(() => {
        /* 非阻断：本地已切换 */
      });
    }
    message.success(
      guessed === EngineeringIndustry.监理检测 && nextSubtype
        ? `已识别为「${guessed} / ${nextSubtype}」（系统建议，可改选）`
        : `已识别为「${guessed}」（系统建议，可改选）`,
    );
  };

  const selectBiz = (key: EngineeringIndustryType) => {
    setBizKey(key);
    if (key !== EngineeringIndustry.监理检测) setBizSubtype('');
    if (key !== EngineeringIndustry.其他) setBizDetail('');
  };

  const extractField = (field: string) => {
    if (!extracted) {
      message.warning('请先完成解析，或手动编辑补录');
      return;
    }
    if (field === '工程概况') {
      void runReExtractStructure({ qualityTier: 'quality' });
      return;
    }
    if (field === '工程量清单') {
      void runReExtractStructure({ qualityTier: 'light' });
      return;
    }
    if (field === '按技术评分项') {
      void runReExtractStructure({ refreshScores: true });
      return;
    }
    if (field === '按技术标目录要求') {
      message.info(
        techDirText.trim()
          ? '已载入技术标目录模板要求（非招文总目录），可在右侧编辑'
          : tocText.trim()
            ? `${techDirEmptyHint}（招文总目录已抽到 ${tocText.split('\n').filter(Boolean).length} 条，仅供对照）`
            : techDirEmptyHint,
      );
      return;
    }
    if (field === '按已有目录生成') {
      setExistingTocPaste(existingTocText);
      setExistingTocModalOpen(true);
      return;
    }
    if (field === '按分部分项') {
      message.info(
        boq.trim() || boqItems.length
          ? partBasisHint
          : boqEmptyHintForBiz(bizKey || ''),
      );
      return;
    }
    message.info(`${field}可在右侧编辑区手动修改`);
  };

  const onBoqAttachFile = async (file: File) => {
    const result = await readBoqAttachmentText(file);
    if (!result.ok) {
      if (result.reason === 'excel') {
        message.info('请将 Excel 另存为 CSV 或 Markdown 后再上传');
      } else if (result.reason === 'empty') {
        message.warning('附件内容为空');
      } else {
        message.warning('仅支持 .md / .txt / .csv 文本清单');
      }
      return;
    }
    setBoq(result.text);
    setManualDirty(true);
    setBoqItems([]);
    setEditing('boq');
    message.success(`已载入附件「${file.name}」，可编辑后保存补录`);
  };

  const parseBanner = buildParseBanner({
    recognizing,
    jobStatus,
    projectParseStatus,
    quality: parseQuality,
    extracted,
    scoreItemCount: scoreItems.length,
    lastParseTier,
    parseError,
  });
  const boqRequired = bizKey !== EngineeringIndustry.监理检测;

  const buildOverviewPayload = () => {
    const docToc = tocText
      .split('\n')
      .map((s) => s.trim())
      .filter(Boolean);
    const techDir = techDirText
      .split('\n')
      .map((s) => s.trim())
      .filter(Boolean);
    const existingToc = existingTocText
      .split('\n')
      .map((s) => s.trimEnd())
      .filter((s) => s.trim());
    // 按当前目录依据页签决定写入 overview.toc 的来源（供后续规划消费）
    let basisToc = docToc;
    let basisMode: 'score' | 'tech_dir' | 'existing' | 'part' = 'score';
    if (basis === '按技术标目录要求') {
      basisMode = 'tech_dir';
      basisToc = techDir.length ? techDir : docToc;
    } else if (basis === '按已有目录生成') {
      basisMode = 'existing';
      basisToc = existingToc.length
        ? existingToc.map((s) => s.trim()).filter(Boolean)
        : docToc;
    } else if (basis === '按分部分项') {
      basisMode = 'part';
      const partLines = (partBasisText.trim() ? partBasisText : basisEditorValue)
        .split('\n')
        .map((s) => s.trim())
        .filter(Boolean)
        .filter((s) => !s.startsWith('依据工程量清单'));
      basisToc = partLines.length ? partLines : docToc;
    } else {
      basisMode = 'score';
      // 评分项模式仍保留招文 toc，规划侧另读 scores
      basisToc = docToc;
    }
    return {
      title: title.trim() || '未命名方案',
      summary: overview.trim(),
      toc: basisToc,
      sections: basisToc,
      doc_toc: docToc,
      tech_dir: techDir,
      existing_toc: existingToc,
      existing_toc_text: existingTocText,
      part_basis_text: partBasisText,
      basis_mode: basisMode,
      lots,
      lot_rules: lotRules || null,
      selected_lot_id: selectedLotId,
      ...(overviewFacts ? { facts: overviewFacts } : {}),
      ...(overviewExtras.missing_fields ? { missing_fields: overviewExtras.missing_fields } : {}),
      ...(overviewExtras.summary_source
        ? { summary_source: overviewExtras.summary_source }
        : {}),
      ...(overviewExtras.procurement_scope
        ? { procurement_scope: overviewExtras.procurement_scope }
        : {}),
    };
  };

  const openLotModal = (reselect: boolean) => {
    if (lots.length < 2) {
      message.info('当前招文未识别到多个标段');
      return;
    }
    if (reselect) {
      modal.confirm({
        title: '更换写作标段',
        content: lotLocked
          ? '标段已锁定。更换将回退到解析步骤，并作废已保存的规划、目录与正文。确认继续？'
          : '改选后仅按新标段重新过滤工程量清单展示。确认继续？',
        okText: '继续选择',
        onOk: () => {
          setLotPick(selectedLotId || lots[0]?.id || null);
          setLotModalOpen(true);
        },
      });
      return;
    }
    setLotPick(selectedLotId || lots[0]?.id || null);
    setLotModalOpen(true);
  };

  const confirmLotSelection = async () => {
    if (!lotPick) {
      message.warning('请选择一个标段');
      return;
    }
    const lot = lots.find((l) => l.id === lotPick);
    setSelectedLotId(lotPick);
    setLotModalOpen(false);
    const id = projectId || routeId;
    if (id) {
      try {
        const saved = await patchParseResult(id, {
          overview: {
            ...buildOverviewPayload(),
            selected_lot_id: lotPick,
            lots,
            lot_rules: lotRules || null,
          },
          expected_revision: parseRevision,
          relock_lot: lotLocked && lotPick !== selectedLotId,
        });
        setParseRevision(saved.revision ?? parseRevision);
        if (lotLocked && lotPick !== selectedLotId) {
          setLotLocked(false);
        }
      } catch {
        /* 本地已选，下次保存会带上 */
      }
    }
    message.success(
      lot
        ? lotLocked && lotPick !== selectedLotId
          ? `已改选「${lot.name}」，下游规划/目录/正文已回退`
          : `已选择「${lot.name}」：清单按对应附件过滤`
        : '已保存标段选择',
    );
  };

  const runExistingTocExtract = async () => {
    const id = projectId || routeId;
    if (!id) {
      message.error('项目尚未创建完成');
      return;
    }
    const pasted = existingTocPaste.trim();
    if (!pasted) {
      message.warning('请先粘贴已有目录纯文本');
      return;
    }
    setExistingTocExtracting(true);
    try {
      const result = await formatExistingToc(id, {
        text: pasted,
        model_tier: model === 'expert' ? 'expert' : model === 'flagship' ? 'flagship' : 'standard',
      });
      const md = (result.markdown || result.toc.join('\n')).trim();
      if (!md) {
        message.warning('未解析出目录行，请检查粘贴内容');
        return;
      }
      setExistingTocText(md);
      setExistingTocModalOpen(false);
      setEditing('basis');
      setBasis('按已有目录生成');
      message.success(
        result.source === 'llm' ? '已智能提取并覆盖已有目录' : '已本地清洗并覆盖已有目录',
      );
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '提取已有目录失败';
      message.error(msg);
    } finally {
      setExistingTocExtracting(false);
    }
  };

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
      const scoresPayload = scoreItems
        .filter((s) => s.name.trim() || (s.detail || '').trim())
        .map((s) => ({
          id: s.id,
          name: s.name.trim() || (s.detail || '').trim().split('\n')[0] || '未命名评分项',
          points: s.points ?? null,
          detail: (s.detail || '').trim(),
          source: s.source || 'manual',
          ...(s.category ? { category: s.category } : {}),
          ...(s.section ? { section: s.section } : {}),
          ...(s.confidence != null ? { confidence: s.confidence } : {}),
        }));
      const saved = await patchParseResult(id, {
        overview: buildOverviewPayload(),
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
    const scoresPayload = scoreItems
      .filter((s) => s.name.trim() || (s.detail || '').trim())
      .map((s) => ({
        id: s.id,
        name: s.name.trim() || (s.detail || '').trim().split('\n')[0] || '未命名评分项',
        points: s.points ?? null,
        detail: (s.detail || '').trim(),
        source: s.source || 'manual',
        ...(s.category ? { category: s.category } : {}),
        ...(s.section ? { section: s.section } : {}),
        ...(s.confidence != null ? { confidence: s.confidence } : {}),
      }));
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
        overview: buildOverviewPayload(),
        scores: scoresPayload,
        boq: boq.trim() || null,
        expected_revision: parseRevision,
      });
      setParseRevision(saved.revision ?? parseRevision);
      setManualDirty(false);
      try {
        await confirmParseResult(id);
      } catch (err) {
        const required =
          err instanceof ApiError && Array.isArray((err.data as { required_acknowledgements?: unknown } | undefined)?.required_acknowledgements)
            ? ((err.data as { required_acknowledgements: string[] }).required_acknowledgements)
            : err instanceof ApiError && err.code === 40041
              ? ['empty_scores']
              : err instanceof ApiError && err.code === 40043
                ? ['low_confidence']
                : err instanceof ApiError && err.code === 40047
                  ? ['empty_scores', 'low_confidence']
                  : [];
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
          await confirmParseResult(id, {
            acknowledge_empty_scores: needEmpty,
            acknowledge_low_confidence: needLow,
          });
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

  // /bids/new：最小创建表单，用户确认后再建项目
  if (!routeId && !createReady) {
    return (
      <WritingShell step="extract" bidId="new" reached="extract" hideHeader>
        <div className={`writing-page writing-entry ${createStyles.page}`}>
          <div className={createStyles.cardWrap}>
            <section className={`wc-block ${createStyles.createCard}`}>
              <h2 className={createStyles.title}>创建标书方案</h2>
              <div className={createStyles.body}>
                <Input
                  value={title}
                  placeholder="方案名称"
                  maxLength={200}
                  onChange={(e) => setTitle(e.target.value)}
                />
                <Radio.Group
                  value={bizKey || undefined}
                  onChange={(e) => selectBiz(e.target.value)}
                  optionType="button"
                  options={bizOptions.map((b) => ({ label: b.label, value: b.key }))}
                  className={createStyles.bizGroup}
                />
                {bizKey === EngineeringIndustry.监理检测 ? (
                  <Radio.Group
                    value={bizSubtype || undefined}
                    onChange={(e) => setBizSubtype(e.target.value)}
                    optionType="button"
                    options={subtypeOptions.map((s) => ({ label: s.label, value: s.key }))}
                  />
                ) : null}
                {bizKey === EngineeringIndustry.其他 ? (
                  <Input
                    value={bizDetail}
                    placeholder="请填写具体工程/服务类别"
                    maxLength={80}
                    showCount
                    onChange={(e) => setBizDetail(e.target.value)}
                  />
                ) : null}
                <Button type="primary" size="large" loading={creating} onClick={() => void onCreateProject()}>
                  创建并开始
                </Button>
              </div>
            </section>
          </div>
          <p className={createStyles.pipelineHint}>四步完成标书撰写</p>
          <WritingCreatePipeline />
        </div>
      </WritingShell>
    );
  }

  return (
    <WritingShell
      step="extract"
      bidId={bidId}
      reached={reachedStep}
      footer={
        <WritingFooterBar
          center={
            <Space>
              <Button
                icon={<ReloadOutlined />}
                disabled={!sourceFileId || creating}
                loading={recognizing}
                onClick={() => startOrRetryParse()}
              >
                {extracted || jobStatus === 'succeeded' || jobStatus === 'manual'
                  ? '重新解析'
                  : '开始解析'}
              </Button>
              <Dropdown
                disabled={creating || !(extracted || jobStatus === 'succeeded' || jobStatus === 'manual')}
                menu={{
                  items: [
                    {
                      key: 'structure',
                      label: '重抽目录/清单（零成本）',
                      onClick: () => void runReExtractStructure(),
                    },
                    {
                      key: 'scores',
                      label: '重抽评分（调用 LLM）',
                      onClick: () => confirmRefreshScores(),
                    },
                  ],
                }}
              >
                <Button loading={recognizing} icon={<DownOutlined />}>
                  重抽目录/清单
                </Button>
              </Dropdown>
              <Button loading={savingManual} disabled={creating || !overview.trim()} onClick={() => void saveManualPatch()}>
                保存补录
              </Button>
              <Button type="primary" size="large" loading={creating || recognizing} onClick={() => void goNext()}>
                生成项目规划
              </Button>
            </Space>
          }
        />
      }
    >
      <div
        className={`writing-split extract-layout ${editing ? 'has-editor-aside' : ''} ${
          editing && asideExpanded ? 'is-aside-expanded' : ''
        }`}
      >
        <div className="writing-split-main writing-page writing-entry">
          <section className="wc-block">
            <button
              type="button"
              className={`svc-config-trigger ${svcConfigOpen ? 'is-open' : ''}`}
              aria-expanded={svcConfigOpen}
              onClick={() => setSvcConfigOpen((v) => !v)}
            >
              <div className="wc-section-title">
                <span className="wc-section-mark" />
                服务配置
              </div>
              <span className="svc-config-trigger-right">
                {!svcConfigOpen ? (
                  <span className="meta">
                    {extractModes.find((m) => m.key === extractMode)?.title} ·{' '}
                    {modelOptions.find((m) => m.key === model)?.title}
                  </span>
                ) : null}
                <DownOutlined className="svc-config-chevron" />
              </span>
            </button>
            {svcConfigOpen ? (
              <div className="svc-config">
                <div className="svc-config-group">
                  <div className="svc-config-label">提取方式</div>
                  <div className="svc-config-row is-extract">
                    {extractModes.map((item) => (
                      <button
                        key={item.key}
                        type="button"
                        className={`svc-card ${extractMode === item.key ? 'is-active' : ''}`}
                        onClick={() => setExtractMode(item.key)}
                      >
                        {extractMode === item.key ? (
                          <span className="svc-card-check">
                            <CheckOutlined />
                          </span>
                        ) : null}
                        <span className="svc-card-head">
                          <span className="svc-card-icon">{item.icon}</span>
                          <span className="svc-card-title">{item.title}</span>
                        </span>
                        <span className="svc-card-desc">{item.desc}</span>
                      </button>
                    ))}
                  </div>
                </div>
                <div className="svc-config-group">
                  <div className="svc-config-label">模型</div>
                  <div className="svc-config-row is-model">
                    {modelOptions.map((item) => (
                      <button
                        key={item.key}
                        type="button"
                        className={`svc-card ${model === item.key ? 'is-active' : ''}`}
                        onClick={() => setModel(item.key)}
                      >
                        {model === item.key ? (
                          <span className="svc-card-check">
                            <CheckOutlined />
                          </span>
                        ) : null}
                        <span className="svc-card-head">
                          <span className="svc-card-icon">{item.icon}</span>
                          <span className="svc-card-title">{item.title}</span>
                        </span>
                        <span className="svc-card-desc">{item.desc}</span>
                      </button>
                    ))}
                  </div>
                </div>
              </div>
            ) : null}
          </section>

          <section className="wc-block">
            <SectionBar title="招标文件" />
            {parseError ? (
              <Alert
                type="warning"
                showIcon
                style={{ marginBottom: 12 }}
                message="解析未成功"
                description={`${parseError} 可改传 Markdown（.md），或直接编辑工程概况后点「保存补录」。`}
              />
            ) : null}
            {!parseError && sourceFileId && !extracted && !recognizing ? (
              <Alert
                type="info"
                showIcon
                style={{ marginBottom: 12 }}
                message="文件已就绪"
                description="请确认提取方式后点击底部「开始解析」。离开本页再回来会保留已上传文件。"
              />
            ) : null}
            {parseBanner ? (
              <Alert
                type={parseBanner.alertType}
                showIcon
                style={{ marginBottom: 12 }}
                message={parseBanner.message}
                description={parseBanner.description}
              />
            ) : null}
            <ParseModulesBar preview={parsePreview} recognizing={recognizing} />
            <Upload.Dragger
              accept=".pdf,.doc,.docx,.md,.markdown,.txt"
              maxCount={1}
              beforeUpload={onUpload}
              showUploadList={false}
              className="wc-upload-area wc-upload-area--entry"
              disabled={recognizing || creating}
            >
              {fileName ? (
                <div className="wc-upload-file">
                  <FileWordOutlined style={{ fontSize: 36, color: '#3E7BFA' }} />
                  <div>{fileName}</div>
                  <div className="wc-upload-tip">
                    {sourceKind === 'md' ? 'Markdown 源' : '原件'}
                    {sourceFileId ? ` · ${sourceFileId.slice(0, 8)}` : ''}
                    （点击或拖拽可更换）
                  </div>
                </div>
              ) : (
                <>
                  <p className="ant-upload-drag-icon">
                    <InboxOutlined />
                  </p>
                  <p className="ant-upload-text">上传招标原件或 Markdown</p>
                  <p className="ant-upload-hint">
                    支持 PDF / DOC / DOCX / MD，单文件 ≤200MB；上传后请点「开始解析」（不会自动解析）
                  </p>
                </>
              )}
            </Upload.Dragger>
          </section>

          <section className="wc-block">
            <SectionBar
              title="方案类型"
              extra={
                <Space size={8} align="center">
                  <span style={{ fontSize: 13, color: 'var(--color-text-secondary)' }}>
                    智能识别
                  </span>
                  <Switch
                    size="small"
                    checked={bizAutoRecognize}
                    disabled={!fileName && !overview.trim() && !title.trim()}
                    onChange={(checked) => {
                      setBizAutoRecognize(checked);
                      if (checked) runRecognize();
                    }}
                  />
                </Space>
              }
            />
            <div className="biz-type-row extract-biz-row">
              {bizOptions.map((item) => {
                const active = bizKey === item.key;
                return (
                  <button
                    key={item.key}
                    type="button"
                    className={`biz-type-card ${active ? 'is-active' : ''}`}
                    onClick={() => selectBiz(item.key)}
                  >
                    {item.label}
                  </button>
                );
              })}
            </div>
            {detectedBiz ? (
              <div
                style={{
                  marginTop: 8,
                  fontSize: 13,
                  color: 'var(--color-text-secondary)',
                }}
              >
                系统建议：{detectedBiz}
                {detectedSubtype ? ` / ${detectedSubtype}` : ''}
                {bizKey && detectedBiz !== bizKey ? '（与当前选择不同，以手选为准）' : ''}
              </div>
            ) : null}
            {bizKey === EngineeringIndustry.监理检测 ? (
              <div style={{ marginTop: 12 }}>
                <Radio.Group
                  value={bizSubtype || undefined}
                  onChange={(e) => setBizSubtype(e.target.value)}
                  optionType="button"
                  options={subtypeOptions.map((s) => ({ label: s.label, value: s.key }))}
                />
              </div>
            ) : null}
            {bizKey === EngineeringIndustry.其他 ? (
              <div style={{ marginTop: 12 }}>
                <Input
                  value={bizDetail}
                  placeholder="请填写具体工程/服务类别（1–80 字）"
                  maxLength={80}
                  showCount
                  onChange={(e) => setBizDetail(e.target.value)}
                />
              </div>
            ) : null}
          </section>

          <section className="wc-block">
            <SectionBar title="方案名称" />
            <Input
              size="large"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="请输入方案名称"
              maxLength={100}
              showCount
            />
            {lots.length >= 2 ? (
              <div
                style={{
                  marginTop: 12,
                  display: 'flex',
                  alignItems: 'center',
                  gap: 8,
                  flexWrap: 'wrap',
                }}
              >
                <span style={{ color: 'var(--color-text-secondary)', fontSize: 13 }}>写作标段</span>
                <strong style={{ fontSize: 13 }}>
                  {selectedLot?.name || '未选择（请先分包选择）'}
                </strong>
                <Button type="link" size="small" onClick={() => openLotModal(Boolean(selectedLotId))}>
                  {selectedLotId ? '更换标段' : '分包选择'}
                </Button>
              </div>
            ) : null}
            {projectId ? (
              <div style={{ marginTop: 16 }}>
                <EntryKnowledgeSelect
                  projectId={projectId}
                  value={knowledgeIds}
                  onChange={setKnowledgeIds}
                />
              </div>
            ) : null}
          </section>

          <section className="wc-block">
            <SectionBar title="项目基础信息" />

            <div
              className={`info-card ${editing === 'overview' ? 'is-focused' : ''}`}
              onClick={() => extracted && setEditing('overview')}
            >
              <div className="info-card-head">
                <span>
                  <span className="req">*</span> 工程概况
                </span>
                <Space size={0} onClick={(e) => e.stopPropagation()}>
                  <Button
                    type="link"
                    size="small"
                    icon={<EyeOutlined />}
                    disabled={!extracted}
                    onClick={() => setEditing('overview')}
                  >
                    查看
                  </Button>
                  <Button
                    type="link"
                    size="small"
                    icon={<FileSearchOutlined />}
                    onClick={() => extractField('工程概况')}
                  >
                    从招标文件提取
                  </Button>
                </Space>
              </div>
              <div className="info-card-body pre">
                {overviewFacts ? <OverviewFactsList facts={overviewFacts} /> : null}
                {overview || '暂无内容，请从招标文件提取'}
              </div>
            </div>

            <div
              className={`info-card ${editing === 'boq' ? 'is-focused' : ''}`}
              onClick={() => extracted && setEditing('boq')}
            >
              <div className="info-card-head">
                <span>
                  {boqRequired ? <span className="req">*</span> : null}{' '}
                  {showProcurementAsPrimary ? '采购需求 / 服务内容' : '工程量清单'}
                  {!boqRequired && !showProcurementAsPrimary ? (
                    <span style={{ marginLeft: 8, fontWeight: 400, color: 'var(--color-text-secondary)' }}>
                      （监理类非必填）
                    </span>
                  ) : null}
                  {showProcurementAsPrimary ? (
                    <span style={{ marginLeft: 8, fontWeight: 400, color: 'var(--color-text-secondary)' }}>
                      （{procurementScope.items.length} 项）
                    </span>
                  ) : null}
                  {selectedLot?.attachment ? (
                    <span style={{ marginLeft: 8, fontWeight: 400, color: 'var(--color-text-secondary)' }}>
                      （{selectedLot.attachment} · {displayedBoqItems.length} 条）
                    </span>
                  ) : null}
                </span>
                <Space size={0} onClick={(e) => e.stopPropagation()}>
                  <Button
                    type="link"
                    size="small"
                    icon={<EyeOutlined />}
                    disabled={!extracted}
                    onClick={() => setEditing('boq')}
                  >
                    查看
                  </Button>
                  <Button
                    type="link"
                    size="small"
                    icon={<FileSearchOutlined />}
                    onClick={() => extractField('工程量清单')}
                  >
                    从招标文件提取
                  </Button>
                  <Button
                    type="link"
                    size="small"
                    icon={<UploadOutlined />}
                    onClick={() => boqAttachInputRef.current?.click()}
                  >
                    从附件提取
                  </Button>
                  <input
                    ref={boqAttachInputRef}
                    type="file"
                    accept={boqAttachmentAccept}
                    style={{ display: 'none' }}
                    onChange={(e) => {
                      const f = e.target.files?.[0];
                      e.target.value = '';
                      if (f) void onBoqAttachFile(f);
                    }}
                  />
                </Space>
              </div>
              <div
                className="info-card-body"
                onClick={(e) => {
                  if (displayedBoqItems.length) e.stopPropagation();
                }}
              >
                {displayedBoqItems.length ? (
                  <Table
                    size="small"
                    pagination={{ pageSize: 8, size: 'small' }}
                    rowKey={(_, i) => String(i)}
                    dataSource={displayedBoqItems}
                    scroll={{ x: true }}
                    columns={[
                      { title: '分部', dataIndex: 'group', width: 120, ellipsis: true },
                      { title: '序号', dataIndex: 'seq', width: 56 },
                      { title: '项目名称', dataIndex: 'name', ellipsis: true },
                      { title: '单位', dataIndex: 'unit', width: 56 },
                      { title: '工程量', dataIndex: 'qty', width: 72 },
                      { title: '限价', dataIndex: 'price', width: 80 },
                    ]}
                  />
                ) : (
                  <>
                    {overviewExtras.procurement_scope ? (
                      <ProcurementScopeList scope={overviewExtras.procurement_scope} />
                    ) : null}
                    {!showProcurementAsPrimary ? (
                      <pre className="info-card-body pre" style={{ margin: 0, border: 'none', padding: 0 }}>
                        {boq || boqEmptyHintForBiz(bizKey || '')}
                      </pre>
                    ) : null}
                  </>
                )}
              </div>
            </div>
          </section>

          <section className="wc-block">
            <div className="info-card info-card--upload">
              <div className="info-card-head">
                <span>工程图纸</span>
              </div>
              <Alert
                type="info"
                showIcon
                message="工程图纸暂不支持独立上传"
                description="请将图纸包含在招标文件中一并解析；独立图纸解析将在具备真实处理链路后开放。"
              />
            </div>
          </section>

          <section className="wc-block">
            <SectionBar
              title="技术标目录依据"
              extra={
                <div className="basis-tabs">
                  {basisModes.map((m) => (
                    <button
                      key={m}
                      type="button"
                      className={`basis-tab ${basis === m ? 'is-active' : ''}`}
                      onClick={() => {
                        preserveWritingMainScroll(() => {
                          setBasis(m);
                          if (extracted) setEditing('basis');
                        });
                      }}
                    >
                      {basis === m ? <CheckOutlined className="basis-tab-check" /> : null}
                      {m}
                    </button>
                  ))}
                </div>
              }
            />
            <div
              className={`info-card ${editing === 'basis' ? 'is-focused' : ''}`}
              onClick={() =>
                extracted &&
                preserveWritingMainScroll(() => {
                  setEditing('basis');
                })
              }
            >
              <div className="info-card-head">
                <span>
                  <span className="req">*</span> {basis}
                </span>
                <Space size={0} onClick={(e) => e.stopPropagation()}>
                  <Button
                    type="link"
                    size="small"
                    icon={<EyeOutlined />}
                    disabled={!extracted}
                    onClick={() =>
                      preserveWritingMainScroll(() => {
                        setEditing('basis');
                      })
                    }
                  >
                    查看
                  </Button>
                  <Button
                    type="link"
                    size="small"
                    icon={<FileSearchOutlined />}
                    onClick={() => extractField(basis)}
                  >
                    {basis === '按已有目录生成' ? '提取已有目录' : '从招标文件提取'}
                  </Button>
                </Space>
              </div>
              <pre className="info-card-body pre">
                {extracted ? basisBody : '暂无内容，请从招标文件提取'}
              </pre>
            </div>
          </section>

          <section className="wc-block">
            <SectionBar title="暗标要求" />
            {darkAbsentNote ? (
              <Alert
                type="info"
                showIcon
                style={{ marginBottom: 12 }}
                message="原文未明确暗标要求"
                description={`${darkAbsentNote}。可手工补录后继续；与抽取失败不同。`}
              />
            ) : null}
            <div className="dark-list">
              <button
                type="button"
                className={`dark-row ${editing === 'darkCreate' ? 'is-active' : ''}`}
                onClick={() => setEditing('darkCreate')}
              >
                <span>暗标创作要求</span>
                <span className="dark-row-action">
                  <EyeOutlined /> 查看
                </span>
              </button>
              <button
                type="button"
                className={`dark-row ${editing === 'darkLayout' ? 'is-active' : ''}`}
                onClick={() => setEditing('darkLayout')}
              >
                <span>暗标排版要求</span>
                <span className="dark-row-action">
                  <EyeOutlined /> 查看
                </span>
              </button>
            </div>
          </section>
        </div>

        {editing ? (
          <aside className={`writing-split-aside${asideExpanded ? ' is-expanded' : ''}`}>
            <div className="aside-editor-head">
              <strong>{editorTitle}</strong>
              <Space>
                {editingScoreTable ? (
                  <Button
                    type="link"
                    size="small"
                    onClick={() => editScoreItems((prev) => [...prev, emptyScoreItem()])}
                  >
                    新增评分项
                  </Button>
                ) : editing === 'boq' && showProcurementAsPrimary ? (
                  <span className="meta">{procurementScope.items.length} 项</span>
                ) : editing === 'boq' && displayedBoqItems.length ? (
                  <span className="meta">{displayedBoqItems.length} 条</span>
                ) : null}
                <Tooltip title={asideExpanded ? '退出展开' : '展开查看'}>
                  <Button
                    type="text"
                    size="small"
                    aria-label={asideExpanded ? '退出展开' : '展开查看'}
                    icon={asideExpanded ? <CompressOutlined /> : <ExpandOutlined />}
                    onClick={() => (asideExpanded ? exitAsideExpand() : enterAsideExpand())}
                  />
                </Tooltip>
                <Button type="text" size="small" onClick={closeAside}>
                  ×
                </Button>
              </Space>
            </div>
            {editingScoreTable ? (
              <div className="aside-editor-body" style={{ padding: 12, overflow: 'auto' }}>
                <Table
                  size="small"
                  pagination={false}
                  rowKey="id"
                  dataSource={scoreItems}
                  locale={{ emptyText: '暂无评分项，可新增或粘贴招文评分段落后自动拆分' }}
                  columns={[
                    {
                      title: '名称',
                      dataIndex: 'name',
                      render: (_: unknown, row: ScoreItem) => (
                        <Input
                          value={row.name}
                          placeholder="评分项名称"
                          onChange={(e) =>
                            editScoreItems((prev) =>
                              prev.map((it) =>
                                it.id === row.id ? { ...it, name: e.target.value } : it,
                              ),
                            )
                          }
                        />
                      ),
                    },
                    {
                      title: '分值',
                      dataIndex: 'points',
                      width: 88,
                      render: (_: unknown, row: ScoreItem) => (
                        <InputNumber
                          value={typeof row.points === 'number' ? row.points : undefined}
                          min={0}
                          max={100}
                          style={{ width: '100%' }}
                          onChange={(v) =>
                            editScoreItems((prev) =>
                              prev.map((it) =>
                                it.id === row.id ? { ...it, points: v ?? null } : it,
                              ),
                            )
                          }
                        />
                      ),
                    },
                    {
                      title: '细则',
                      dataIndex: 'detail',
                      render: (_: unknown, row: ScoreItem) => (
                        <Input.TextArea
                          value={row.detail || ''}
                          autoSize={{ minRows: 1 }}
                          placeholder="评分细则"
                          onChange={(e) =>
                            editScoreItems((prev) =>
                              prev.map((it) =>
                                it.id === row.id ? { ...it, detail: e.target.value } : it,
                              ),
                            )
                          }
                        />
                      ),
                    },
                    {
                      title: '',
                      width: 48,
                      render: (_: unknown, row: ScoreItem) => (
                        <Popconfirm
                          title="确认删除该评分项？"
                          okText="删除"
                          cancelText="取消"
                          okButtonProps={{ danger: true }}
                          onConfirm={() =>
                            editScoreItems((prev) => prev.filter((it) => it.id !== row.id))
                          }
                        >
                          <Button
                            type="link"
                            size="small"
                            danger
                            aria-label="删除评分项"
                            icon={<DeleteOutlined />}
                          />
                        </Popconfirm>
                      ),
                    },
                  ]}
                />
                <Input.TextArea
                  style={{ marginTop: 12 }}
                  rows={3}
                  placeholder="也可粘贴整段评分标准文本，失焦后自动拆项"
                  onBlur={(e) => {
                    const v = e.target.value.trim();
                    if (!v) return;
                    editScoreItems(parseScoreTextToItems(v));
                    e.target.value = '';
                  }}
                />
              </div>
            ) : editing === 'boq' && showProcurementAsPrimary ? (
              <div className="aside-editor-body" style={{ padding: 12, overflow: 'auto' }}>
                <ProcurementScopeList
                  scope={overviewExtras.procurement_scope}
                  variant="aside"
                />
              </div>
            ) : editing === 'boq' && displayedBoqItems.length ? (
              <div className="aside-editor-body" style={{ padding: 12, overflow: 'auto' }}>
                <Table
                  size="small"
                  pagination={{ pageSize: 12, size: 'small' }}
                  rowKey={(_, i) => String(i)}
                  dataSource={displayedBoqItems}
                  scroll={{ x: true }}
                  locale={{ emptyText: boqEmptyHint }}
                  columns={[
                    { title: '分部', dataIndex: 'group', width: 110, ellipsis: true },
                    { title: '序号', dataIndex: 'seq', width: 52 },
                    { title: '项目名称', dataIndex: 'name', ellipsis: true },
                    { title: '特征', dataIndex: 'feature', ellipsis: true, width: 140 },
                    { title: '单位', dataIndex: 'unit', width: 52 },
                    { title: '工程量', dataIndex: 'qty', width: 72 },
                    { title: '限价', dataIndex: 'price', width: 80 },
                  ]}
                />
                <div
                  style={{
                    marginTop: 10,
                    color: 'var(--color-text-secondary)',
                    fontSize: 12,
                    lineHeight: 1.5,
                  }}
                >
                  清单以结构化表格查看（当前标段 {displayedBoqItems.length}{' '}
                  条）。下方原文仅作补录/对照，非招文 Markdown 原文。
                </div>
                <Input.TextArea
                  style={{ marginTop: 8 }}
                  value={boq}
                  onChange={(e) => {
                    setManualDirty(true);
                    setBoq(e.target.value);
                  }}
                  autoSize={{ minRows: 3, maxRows: 8 }}
                  placeholder="可选：补录清单摘要文本（完整条目以表格为准）"
                />
              </div>
            ) : (
              <Input.TextArea
                value={editorValue}
                onChange={(e) => setEditorValue(e.target.value)}
                placeholder={`请填写或编辑${editorTitle}`}
                className="aside-editor-body"
              />
            )}
          </aside>
        ) : null}
      </div>
      <Modal
        title="分包选择"
        open={lotModalOpen}
        onCancel={() => {
          // 首次必选：允许关，但提示未选则清单仍全量
          setLotModalOpen(false);
          if (!selectedLotId && lots.length >= 2) {
            message.info('未选择标段时清单仍显示全量；可随时在方案名称下「分包选择」');
          }
        }}
        width={720}
        destroyOnClose
        footer={[
          <Button key="cancel" onClick={() => setLotModalOpen(false)}>
            取消
          </Button>,
          <Button key="ok" type="primary" onClick={() => void confirmLotSelection()}>
            确认
          </Button>,
        ]}
      >
        {lotRules ? (
          <div style={{ marginBottom: 16 }}>
            <div style={{ fontWeight: 600, marginBottom: 6 }}>文件规则提醒信息汇总</div>
            <div
              style={{
                maxHeight: 140,
                overflow: 'auto',
                color: 'var(--color-text-secondary)',
                fontSize: 13,
                lineHeight: 1.6,
              }}
            >
              {lotRules}
            </div>
          </div>
        ) : null}
        <div style={{ fontWeight: 600, marginBottom: 8 }}>分包列表</div>
        <Radio.Group
          style={{ width: '100%' }}
          value={lotPick || undefined}
          onChange={(e) => setLotPick(e.target.value)}
        >
          <Table
            size="small"
            pagination={false}
            rowKey="id"
            dataSource={lots}
            onRow={(row) => ({
              onClick: () => setLotPick(row.id),
              style: { cursor: 'pointer' },
            })}
            columns={[
              {
                title: '',
                width: 48,
                render: (_: unknown, row: LotOption) => <Radio value={row.id} />,
              },
              { title: '分包名称', dataIndex: 'name' },
              {
                title: '分包简介',
                render: (_: unknown, row: LotOption) => {
                  const parts = [
                    row.brief,
                    row.attachment,
                    row.budget ? `预算约 ${row.budget} 元` : null,
                  ].filter(Boolean);
                  return parts.join(' · ') || '—';
                },
              },
              {
                title: '投标截止日期',
                dataIndex: 'end_date',
                width: 140,
                render: (v: string | null | undefined) => v || '—',
              },
            ]}
          />
        </Radio.Group>
        <p className="meta" style={{ marginTop: 12 }}>
          确认后仅按所选标段过滤清单；已保存目录/规划不会自动作废。
        </p>
      </Modal>
      <Modal
        title="提取已有目录"
        open={existingTocModalOpen}
        onCancel={() => !existingTocExtracting && setExistingTocModalOpen(false)}
        width={720}
        destroyOnClose
        footer={[
          <Button
            key="cancel"
            disabled={existingTocExtracting}
            onClick={() => setExistingTocModalOpen(false)}
          >
            取消
          </Button>,
          <Button
            key="ok"
            type="primary"
            loading={existingTocExtracting}
            onClick={() => void runExistingTocExtract()}
          >
            智能提取
          </Button>,
        ]}
      >
        <p className="meta" style={{ marginBottom: 8 }}>
          注意：可将已有目录粘贴到以下输入框，仅支持纯文本粘贴；智能提取后将覆盖当前「按已有目录生成」内容。
        </p>
        <Input.TextArea
          rows={14}
          value={existingTocPaste}
          onChange={(e) => setExistingTocPaste(e.target.value)}
          placeholder="将您需要解析的已有目录粘贴到此处"
          maxLength={100000}
          showCount
        />
      </Modal>
    </WritingShell>
  );
}
