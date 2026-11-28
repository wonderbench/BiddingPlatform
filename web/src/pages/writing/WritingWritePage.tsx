import { Spin } from 'antd';
import type { Key } from 'react';
import { useState } from 'react';
import { useParams } from 'react-router-dom';
import { WritingShell } from '../../layouts/WritingShell';
import { isChapterDone } from './write/chapterProgress';
import { useWriteData } from './write/useWriteData';
import { useWriteDrawer } from './write/useWriteDrawer';
import { useWriteJob } from './write/useWriteJob';
import { useWriteSettings } from './write/useWriteSettings';
import { useWriteTreeOps } from './write/useWriteTreeOps';
import { WriteAlerts } from './write/WriteAlerts';
import { WriteBodyTree } from './write/WriteBodyTree';
import { WriteChapterDrawer } from './write/WriteChapterDrawer';
import { WriteFooter } from './write/WriteFooter';
import { WriteHead } from './write/WriteHead';
import { WriteParagraphSettingsModal } from './write/WriteParagraphSettingsModal';
import styles from './write/WritePage.module.css';

/** Step4 正文：页面壳只做装配，状态与副作用见 ./write/ 下各 hook。 */
export function WritingWritePage() {
  const { id = '' } = useParams();
  const data = useWriteData(id);
  /** 知识策略/设置保存期间禁止发起生成（二者由不同 hook 写入，故状态放在页面壳） */
  const [knowledgePolicyBusy, setKnowledgePolicyBusy] = useState(false);
  const [settingsSaving, setSettingsSaving] = useState(false);
  const drawer = useWriteDrawer(id, data);
  const job = useWriteJob(id, data, { knowledgePolicyBusy, settingsSaving });
  const settings = useWriteSettings(id, data, drawer, job, setSettingsSaving);
  const ops = useWriteTreeOps(id, data, drawer);

  const { tree, chapters, chapterByNode, leaves, stats, loading } = data;
  const { drawerNodeId, drawerChapter } = drawer;
  const { writing, stopping } = job;

  if (loading && !tree.length && !chapters.length) {
    return (
      <WritingShell step="write" bidId={id} reached="write">
        <div style={{ padding: 48, textAlign: 'center' }}>
          <Spin />
        </div>
      </WritingShell>
    );
  }

  const settingsChapterDone = isChapterDone(
    settings.settingsNodeId ? chapterByNode.get(settings.settingsNodeId) : undefined,
  );
  const rewriteLabel = settingsChapterDone ? '重编本段' : '生成本段';

  return (
    <WritingShell
      step="write"
      bidId={id}
      reached="write"
      footer={
        <WriteFooter
          projectId={id}
          writing={writing}
          stopping={stopping}
          tree={tree}
          chapterByNode={chapterByNode}
          providers={job.providers}
          modelRef={job.modelRef}
          onModelChange={job.setModelRef}
          batchDisabled={leaves.length === 0 || knowledgePolicyBusy || settingsSaving}
          batchLabel={job.batchFooterLabel}
          onStop={job.stopWaiting}
          onBatchAll={job.startBatchAll}
          onReload={() => void data.load()}
        />
      }
    >
      <WriteAlerts
        projectId={id}
        error={data.error}
        partialErrors={job.partialErrors}
        onClearPartialErrors={() => job.setPartialErrors([])}
        chapters={chapters}
        writing={writing}
        onReload={() => void data.load()}
      />
      <div className={styles.writeLayout}>
        <WriteHead
          projectId={id}
          projectTitle={data.projectTitle}
          tree={tree}
          stats={stats}
          drawerChapter={drawerChapter}
          chapterByNode={chapterByNode}
          keysToShowLevel={ops.keysToShowLevel}
          onExpandedKeysChange={data.setExpandedKeys}
          onCopyOutline={() => void ops.onCopyOutline()}
          onSupplementImages={drawer.openImagesForCurrent}
          onOpenLeaf={drawer.openLeaf}
        />

        <div className={`${styles.workspace}${drawerNodeId ? ` ${styles.isSplit}` : ''}`}>
          <div className={styles.treePanel}>
            <div className={styles.treeWrap}>
              <WriteBodyTree
                tree={tree}
                chapterByNode={chapterByNode}
                expandedKeys={data.expandedKeys}
                onExpand={(keys) => data.setExpandedKeys(keys as Key[])}
                activeNodeId={drawerNodeId}
                handlers={{
                  onOpenLeaf: drawer.openLeaf,
                  onOpenSettings: settings.openSettings,
                  onGenerateLeaf: (nodeId) => void job.generateLeaf(nodeId),
                  onBatchBranch: job.startBatchBranch,
                  onAddSibling: ops.onAddSibling,
                  onAddChild: ops.onAddChild,
                  onMoveUp: (nodeId) => ops.onMoveSibling(nodeId, 'up'),
                  onMoveDown: (nodeId) => ops.onMoveSibling(nodeId, 'down'),
                  onDeleteNode: ops.onDeleteNode,
                  writing: writing || stopping || knowledgePolicyBusy || settingsSaving,
                }}
              />
            </div>
          </div>
          <WriteChapterDrawer
            open={Boolean(drawerNodeId)}
            projectId={id}
            chapter={drawerChapter}
            scoreItems={drawer.drawerScores}
            knowledgeIds={data.knowledgeIds}
            knowledgeOptions={data.knowledgeOptions}
            // 仅当前段 generating 时标「生成中」；批写中已完成段应可立即查看正文
            writing={drawerChapter?.status === 'generating' || stopping}
            onClose={() => drawer.setDrawerNodeId(null)}
            onSaved={(updated) => {
              data.setChapters((prev) => prev.map((c) => (c.id === updated.id ? updated : c)));
            }}
            onRewrite={settings.rewriteDrawer}
            onKnowledgeChange={data.setKnowledgeIds}
            onKnowledgeBusyChange={setKnowledgePolicyBusy}
            openImagesToken={drawer.openImagesToken}
          />
        </div>
      </div>

      <WriteParagraphSettingsModal
        open={Boolean(settings.settingsNode)}
        projectId={id}
        node={settings.settingsNode}
        isLeaf={settings.settingsIsLeaf}
        initialMeta={settings.settingsInitialMeta}
        knowledgeOptions={data.knowledgeOptions}
        confirmLoading={settingsSaving || (settings.settingsMode === 'rewrite' && writing)}
        modalTitle={settings.settingsMode === 'rewrite' ? rewriteLabel : '设置'}
        okText={settings.settingsMode === 'rewrite' ? rewriteLabel : '保存'}
        onCancel={settings.closeSettings}
        onSave={(payload) => void settings.onSaveSettings(payload)}
      />
    </WritingShell>
  );
}
