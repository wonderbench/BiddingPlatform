import { Button, Space, Table } from 'antd';
import { EyeOutlined, FileSearchOutlined, UploadOutlined } from '@ant-design/icons';
import { SectionBar } from '../../../layouts/WritingShell';
import { OverviewFactsList } from './OverviewFactsList';
import { ProcurementScopeList } from './ProcurementScopeList';
import { boqAttachmentAccept } from './boqAttachment';
import { boqEmptyHintForBiz } from './entryOptions';
import type { EntryDraft } from './useEntryDraft';

/** 项目基础信息：工程概况与工程量清单/采购需求卡片 */
export function ProjectInfoSection({
  d,
  boqRequired,
  extractField,
  onBoqAttachFile,
}: {
  d: EntryDraft;
  boqRequired: boolean;
  extractField: (field: string) => void;
  onBoqAttachFile: (file: File) => Promise<void>;
}) {
  const {
    bizKey,
    extracted,
    overviewFacts,
    overviewExtras,
    boqAttachInputRef,
    overview,
    boq,
    editing,
    setEditing,
    selectedLot,
    displayedBoqItems,
    procurementScope,
    showProcurementAsPrimary,
  } = d;
  return (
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
  );
}
