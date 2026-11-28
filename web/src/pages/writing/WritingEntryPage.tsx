import { Alert } from 'antd';
import { useParams } from 'react-router-dom';
import { useUnsavedGuard } from '../../hooks/useUnsavedGuard';
import { WritingShell } from '../../layouts/WritingShell';
import { EngineeringIndustry } from './extract/bizIndustry';
import { buildParseBanner } from './extract/parseQuality';
import { BasisSection } from './extract/BasisSection';
import { BizTypeSection } from './extract/BizTypeSection';
import { DarkRequirementSection } from './extract/DarkRequirementSection';
import { EditorAside } from './extract/EditorAside';
import { EntryCreateForm } from './extract/EntryCreateForm';
import { EntryFooter } from './extract/EntryFooter';
import { ExistingTocModal } from './extract/ExistingTocModal';
import { LotSelectModal } from './extract/LotSelectModal';
import { PlanNameSection } from './extract/PlanNameSection';
import { ProjectInfoSection } from './extract/ProjectInfoSection';
import { ServiceConfigSection } from './extract/ServiceConfigSection';
import { SourceSection } from './extract/SourceSection';
import { useEntryActions } from './extract/useEntryActions';
import { useEntryDraft } from './extract/useEntryDraft';
import { useEntryLots } from './extract/useEntryLots';
import { useEntryParse } from './extract/useEntryParse';
import { useEntryParseApply } from './extract/useEntryParseApply';
import { useEntrySave } from './extract/useEntrySave';
import { useWritingReachedStep } from './useWritingReachedStep';
import './WritingEntryPage.css';

/** 第①步：提取基础信息（服务配置 / 招文 / 类型 / 名称 + 项目信息） */
export function WritingEntryPage() {
  const { id: routeId } = useParams();
  const d = useEntryDraft(routeId);
  const bidId = d.projectId || routeId || 'new';
  const reachedStep = useWritingReachedStep(d.projectId || routeId);
  useUnsavedGuard(d.manualDirty && !d.recognizing && !d.savingManual && !d.creating, {
    message: '工程概况/评分/清单的补录内容尚未保存，离开后将丢失。',
  });

  const { applyParseResult, applyJobPreview } = useEntryParseApply(d);
  const { startOrRetryParse, runReExtractStructure, confirmRefreshScores, onUpload } = useEntryParse(d, {
    applyParseResult,
    applyJobPreview,
  });
  const { onCreateProject, selectBiz, runRecognize, extractField, onBoqAttachFile, runExistingTocExtract } =
    useEntryActions(d, runReExtractStructure);
  const { openLotModal, confirmLotSelection } = useEntryLots(d);
  const { saveManualPatch, goNext } = useEntrySave(d, openLotModal);

  const parseBanner = buildParseBanner({
    recognizing: d.recognizing,
    jobStatus: d.jobStatus,
    projectParseStatus: d.projectParseStatus,
    quality: d.parseQuality,
    extracted: d.extracted,
    scoreItemCount: d.scoreItems.length,
    lastParseTier: d.lastParseTier,
    parseError: d.parseError,
  });
  const boqRequired = d.bizKey !== EngineeringIndustry.监理检测;

  // /bids/new：最小创建表单，用户确认后再建项目
  if (!routeId && !d.createReady) {
    return (
      <WritingShell step="extract" bidId="new" reached="extract" hideHeader>
        <EntryCreateForm d={d} selectBiz={selectBiz} onCreateProject={onCreateProject} />
      </WritingShell>
    );
  }

  return (
    <WritingShell
      step="extract"
      bidId={bidId}
      reached={reachedStep}
      footer={
        <EntryFooter
          d={d}
          startOrRetryParse={startOrRetryParse}
          runReExtractStructure={runReExtractStructure}
          confirmRefreshScores={confirmRefreshScores}
          saveManualPatch={saveManualPatch}
          goNext={goNext}
        />
      }
    >
      <div
        className={`writing-split extract-layout ${d.editing ? 'has-editor-aside' : ''} ${
          d.editing && d.asideExpanded ? 'is-aside-expanded' : ''
        }`}
      >
        <div className="writing-split-main writing-page writing-entry">
          <ServiceConfigSection d={d} />
          <SourceSection d={d} parseBanner={parseBanner} onUpload={onUpload} />
          <BizTypeSection d={d} runRecognize={runRecognize} selectBiz={selectBiz} />
          <PlanNameSection d={d} openLotModal={openLotModal} />
          <ProjectInfoSection
            d={d}
            boqRequired={boqRequired}
            extractField={extractField}
            onBoqAttachFile={onBoqAttachFile}
          />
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
          <BasisSection d={d} extractField={extractField} />
          <DarkRequirementSection d={d} />
        </div>
        {d.editing ? <EditorAside d={d} /> : null}
      </div>
      <LotSelectModal d={d} confirmLotSelection={confirmLotSelection} />
      <ExistingTocModal d={d} runExistingTocExtract={runExistingTocExtract} />
    </WritingShell>
  );
}
