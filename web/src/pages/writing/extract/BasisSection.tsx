import { Button, Space } from 'antd';
import { CheckOutlined, EyeOutlined, FileSearchOutlined } from '@ant-design/icons';
import { SectionBar } from '../../../layouts/WritingShell';
import { basisModes } from './entryOptions';
import { preserveWritingMainScroll } from './preserveWritingMainScroll';
import type { EntryDraft } from './useEntryDraft';

/** 技术标目录依据页签与预览 */
export function BasisSection({
  d,
  extractField,
}: {
  d: EntryDraft;
  extractField: (field: string) => void;
}) {
  const {
    extracted,
    basis,
    setBasis,
    editing,
    setEditing,
    basisBody,
  } = d;
  return (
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
  );
}
