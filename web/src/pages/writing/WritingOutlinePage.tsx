import { Spin, Splitter } from 'antd';
import { useMemo, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { DirectionEditModal } from '../../components/DirectionEditModal';
import { DirectionsBatchEditModal } from '../../components/DirectionsBatchEditModal';
import { LengthPresetModal } from '../../components/LengthPresetModal';
import { OutlineAiEditModal } from '../../components/OutlineAiEditModal';
import { useUnsavedGuard } from '../../hooks/useUnsavedGuard';
import { WritingShell } from '../../layouts/WritingShell';
import './outline/outlinePage.css';
import { OutlineDirectionsPanel } from './outline/OutlineDirectionsPanel';
import { OutlineFooter } from './outline/OutlineFooter';
import { OutlinePreviewPanel } from './outline/OutlinePreviewPanel';
import { useOutlineData } from './outline/useOutlineData';
import { useOutlineDirectionEdit } from './outline/useOutlineDirectionEdit';
import { useOutlineGeneration } from './outline/useOutlineGeneration';
import { useOutlineSave } from './outline/useOutlineSave';
import { useOutlineTreeEdit } from './outline/useOutlineTreeEdit';

/**
 * Step3：左「目录编写方向」→ 右「预览目录」两段式生成（对齐小晓 IA；Job+轮询）。
 * 页面壳只做装配，状态与副作用见 ./outline/ 下各 hook。
 */
export function WritingOutlinePage() {
  const { id = '' } = useParams();
  const navigate = useNavigate();
  const data = useOutlineData(id);
  const gen = useOutlineGeneration(id, data, navigate);
  const edit = useOutlineTreeEdit(data, gen);
  const save = useOutlineSave(id, data, gen, edit.nodeCount, navigate);
  const dirEdit = useOutlineDirectionEdit(data);
  /** 左栏 Collapse：默认展开编写方向（对齐小晓） */
  const [ctxActiveKeys, setCtxActiveKeys] = useState<string[]>(['directions']);

  const { generating, watching, genPhase, displayDirections, displayTree } = gen;
  const treeSig = useMemo(() => JSON.stringify(data.tree), [data.tree]);
  useUnsavedGuard(!data.loading && !generating && treeSig !== data.savedTreeSig, {
    message: '目录有未保存的修改，离开后将丢失。',
  });

  return (
    <WritingShell
      step="outline"
      bidId={id}
      reached={data.reachedStep}
      footer={
        <OutlineFooter
          projectId={id}
          generating={generating}
          watching={watching}
          coverageBanner={gen.coverageBanner}
          statusHint={gen.statusHint}
          providers={gen.providers}
          modelRef={gen.modelRef}
          onModelChange={gen.setModelRef}
          hasDirections={displayDirections.length > 0}
          empty={data.empty}
          saving={save.saving}
          canBrowseWrite={save.canBrowseWrite}
          onCancelGenerate={gen.onCancelGenerate}
          onGenerate={(mode) => void gen.onGenerate(mode)}
          onDiffAll={() => edit.openAiEdit('diff', null)}
          onConfirmNext={() => void save.onConfirmNext()}
          onSave={() => void save.onSave()}
        />
      }
    >
      <Spin spinning={data.loading} className="outline-spin" wrapperClassName="outline-spin">
        <div className="outline-layout">
          <Splitter className="outline-splitter">
            <Splitter.Panel defaultSize={370} min={280} max="48%">
              <OutlineDirectionsPanel
                projectTitle={data.projectTitle}
                ctxActiveKeys={ctxActiveKeys}
                onCtxActiveKeysChange={setCtxActiveKeys}
                displayDirections={displayDirections}
                generating={generating}
                genPhase={genPhase}
                previewUnpublished={gen.previewUnpublished}
                scoreItems={data.scoreItems}
                overview={data.overview}
                boqItems={data.boqItems}
                boqText={data.boqText}
                onEditAll={() => dirEdit.setBatchEditOpen(true)}
                onEditDirection={dirEdit.setEditDir}
              />
            </Splitter.Panel>
            <Splitter.Panel min={360}>
              <OutlinePreviewPanel
                projectId={id}
                generating={generating}
                genPhase={genPhase}
                hasTree={displayTree.length > 0}
                nodeCount={edit.nodeCount}
                leafCount={edit.leafCount}
                wordLengthMode={data.wordLengthMode}
                segmentWords={data.segmentWords}
                allNodeKeys={edit.allNodeKeys}
                keysToShowLevel={edit.keysToShowLevel}
                expandedKeys={edit.expandedKeys}
                onExpandedKeysChange={edit.setExpandedKeys}
                treeData={edit.treeData}
                treeWrapRef={edit.treeWrapRef}
                treeDragging={edit.treeDragging}
                onTreeDragStart={edit.onTreeDragStart}
                onTreeDragEnd={edit.onTreeDragEnd}
                onTreeDrop={edit.onTreeDrop}
                onCopyOutline={() => void edit.onCopyOutline()}
                onClearOutline={edit.onClearOutline}
              />
            </Splitter.Panel>
          </Splitter>
        </div>
      </Spin>

      <DirectionEditModal
        open={Boolean(dirEdit.editDir)}
        projectId={id}
        direction={dirEdit.editDir}
        onCancel={() => dirEdit.setEditDir(null)}
        onApplied={dirEdit.onDirectionApplied}
      />
      <DirectionsBatchEditModal
        open={dirEdit.batchEditOpen}
        projectId={id ?? ''}
        directions={data.directions}
        hasOutlineTree={data.tree.length > 0}
        onCancel={() => dirEdit.setBatchEditOpen(false)}
        onChanged={dirEdit.onBatchDirectionsChanged}
        onSaved={dirEdit.onBatchDirectionsSaved}
      />
      <OutlineAiEditModal
        open={edit.aiEditOpen}
        projectId={id}
        mode={edit.aiEditMode}
        nodeId={edit.aiEditNodeId}
        sourceTree={data.tree}
        sourceNode={edit.aiSourceNode}
        onCancel={() => edit.setAiEditOpen(false)}
        onApply={edit.onAiApply}
      />
      <LengthPresetModal
        open={save.lengthOpen && !save.canBrowseWrite}
        confirmLoading={save.saving}
        leafCount={edit.leafCount}
        initialMode={data.wordLengthMode}
        initialSegmentWords={data.segmentWords}
        onCancel={() => save.setLengthOpen(false)}
        onOk={(v) => void save.onLengthConfirm(v)}
      />
    </WritingShell>
  );
}
