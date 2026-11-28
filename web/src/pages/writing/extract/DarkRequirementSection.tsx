import { Alert } from 'antd';
import { EyeOutlined } from '@ant-design/icons';
import { SectionBar } from '../../../layouts/WritingShell';
import type { EntryDraft } from './useEntryDraft';

/** 暗标要求入口 */
export function DarkRequirementSection({
  d,
}: {
  d: EntryDraft;
}) {
  const {
    darkAbsentNote,
    editing,
    setEditing,
  } = d;
  return (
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
  );
}
