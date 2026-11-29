import { Spin } from 'antd';
import { useParams } from 'react-router-dom';
import { useUnsavedGuard } from '../../hooks/useUnsavedGuard';
import { CatalogConfigModal } from '../../components/CatalogConfigModal';
import { WritingShell } from '../../layouts/WritingShell';
import { extractPlanOutline } from '../../utils/planOutline';
import { isSubstantialPlanContent } from './plan/planHelpers';
import { PlanContextNav } from './plan/PlanContextNav';
import { PlanDocPanel } from './plan/PlanDocPanel';
import { PlanFooter } from './plan/PlanFooter';
import { usePlanCatalog } from './plan/usePlanCatalog';
import { usePlanData } from './plan/usePlanData';
import './plan/planPage.css';

/**
 * Step2 项目规划：左栏只读 Step1 上下文，右栏规划稿（预览/编辑）。
 * 生成：Worker 流式落库 + 前端短轮询；Job 终态用 SSE（失败则轮询），与写章同构。
 */
export function WritingPlanPage() {
  const { id = '' } = useParams();
  const p = usePlanData(id);
  const { catalogOpen, setCatalogOpen, catalogChapters, onConfirmNext, onCatalogOk } =
    usePlanCatalog(id, p);
  const { content, generating, streamPhase, reachedStep } = p;
  useUnsavedGuard(!p.loading && !generating && content !== p.savedContent, {
    message: '规划正文有未保存的修改，离开后将丢失。',
  });

  const planOutline = extractPlanOutline(content);

  const jumpToOutline = (index: number) => {
    p.setViewMode('preview');
    window.setTimeout(() => {
      document
        .getElementById(`plan-outline-${index}`)
        ?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }, 60);
  };

  const statusHint =
    streamPhase === 'queued'
      ? '排队/连接模型中…'
      : streamPhase === 'streaming'
        ? '输出中…'
        : generating
          ? '项目规划生成中，请勿离开…'
          : null;
  const canBrowseOutline = reachedStep === 'outline' || reachedStep === 'write';
  const nextBlocked =
    !canBrowseOutline &&
    (p.loadFailed ||
      ((Boolean(p.failReason) || p.unpublishedDraft) && !isSubstantialPlanContent(content)));

  return (
    <WritingShell
      step="plan"
      bidId={id}
      reached={reachedStep}
      footer={
        <PlanFooter
          projectId={id}
          generating={generating}
          statusHint={statusHint}
          activeJobIdRef={p.activeJobIdRef}
          providers={p.providers}
          modelRef={p.modelRef}
          onModelChange={p.setModelRef}
          empty={p.empty}
          saving={p.saving}
          loadFailed={p.loadFailed}
          nextBlocked={nextBlocked}
          canBrowseOutline={canBrowseOutline}
          onGenerate={() => void p.onGenerate()}
          onSave={() => void p.onSave()}
          onConfirmNext={() => void onConfirmNext()}
        />
      }
    >
      <Spin spinning={p.loading} className="plan-spin" wrapperClassName="plan-spin">
        <div className={`writing-split has-aside plan-layout${generating ? ' is-generating' : ''}`}>
          <PlanContextNav
            projectId={id}
            projectTitle={p.projectTitle}
            knowledgeIds={p.knowledgeIds}
            planOutline={planOutline}
            generating={generating}
            scoreItems={p.scoreItems}
            overview={p.overview}
            boqItems={p.boqItems}
            boqText={p.boqText}
            onJumpOutline={jumpToOutline}
          />
          <PlanDocPanel
            content={content}
            previewContent={p.previewContent}
            generating={generating}
            streamPhase={streamPhase}
            truncated={p.truncated}
            failReason={p.failReason}
            loadFailed={p.loadFailed}
            viewMode={p.viewMode}
            onViewModeChange={p.setViewMode}
            onContentChange={p.setContent}
            onRetryLoad={p.onRetryLoad}
          />
        </div>
      </Spin>

      <CatalogConfigModal
        open={catalogOpen && !canBrowseOutline}
        confirmLoading={p.saving}
        chapters={catalogChapters}
        initialStyle={p.catalogStyle}
        initialLevel={p.catalogLevel}
        initialDepths={p.chapterDepths}
        onCancel={() => setCatalogOpen(false)}
        onOk={(values) => void onCatalogOk(values)}
      />
    </WritingShell>
  );
}
