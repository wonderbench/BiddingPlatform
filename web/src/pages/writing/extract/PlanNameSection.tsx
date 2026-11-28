import { Button, Input } from 'antd';
import { SectionBar } from '../../../layouts/WritingShell';
import { EntryKnowledgeSelect } from './EntryKnowledgeSelect';
import type { EntryDraft } from './useEntryDraft';

/** 方案名称、写作标段与知识库选择 */
export function PlanNameSection({
  d,
  openLotModal,
}: {
  d: EntryDraft;
  openLotModal: (reselect: boolean) => void;
}) {
  const {
    projectId,
    title,
    setTitle,
    knowledgeIds,
    setKnowledgeIds,
    lots,
    selectedLotId,
    selectedLot,
  } = d;
  return (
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
  );
}
