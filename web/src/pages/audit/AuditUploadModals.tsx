import { CloudUploadOutlined } from '@ant-design/icons';
import { Button, Modal, Upload, message } from 'antd';

const ACCEPT = '.docx,.txt,.md,.markdown';
const MAX_BYTES = 50 * 1024 * 1024;

function UploadDragger({
  fileName,
  emptyTitle,
  onPick,
}: {
  fileName: string | undefined;
  emptyTitle: string;
  onPick: (file: File) => void;
}) {
  return (
    <Upload.Dragger
      accept={ACCEPT}
      maxCount={1}
      showUploadList={false}
      beforeUpload={(file) => {
        if (file.size > MAX_BYTES) {
          message.error('单个文件最大 50MB');
          return Upload.LIST_IGNORE;
        }
        onPick(file);
        return false;
      }}
      className="audit-upload-dragger"
    >
      <p className="audit-upload-icon">
        <CloudUploadOutlined />
      </p>
      <p className="audit-upload-title">{fileName ?? emptyTitle}</p>
      <p className="audit-upload-hint">支持 .docx、.txt、.md，仅 1 个文件，最大 50MB</p>
    </Upload.Dragger>
  );
}

type TenderProps = {
  open: boolean;
  busy: boolean;
  pendingFile: File | null;
  onPick: (file: File) => void;
  onCancel: () => void;
  onOk: () => void;
};

export function AuditTenderModal({ open, busy, pendingFile, onPick, onCancel, onOk }: TenderProps) {
  return (
    <Modal
      title="上传招标文件"
      open={open}
      onCancel={onCancel}
      footer={[
        <Button key="cancel" onClick={onCancel}>
          取消
        </Button>,
        <Button key="ok" type="primary" loading={busy} onClick={onOk}>
          开始读标
        </Button>,
      ]}
      destroyOnHidden
      width={560}
    >
      <UploadDragger
        fileName={pendingFile?.name}
        emptyTitle="将文件拖拽至此区域，或点击添加"
        onPick={onPick}
      />
    </Modal>
  );
}

export type AuditCheckType = 'content' | 'seal';

type BidProps = {
  open: boolean;
  busy: boolean;
  pendingFile: File | null;
  checkTypes: AuditCheckType[];
  onToggleType: (type: AuditCheckType) => void;
  onPick: (file: File) => void;
  onCancel: () => void;
  onOk: () => void;
};

export function AuditBidModal({
  open,
  busy,
  pendingFile,
  checkTypes,
  onToggleType,
  onPick,
  onCancel,
  onOk,
}: BidProps) {
  return (
    <Modal
      title="上传投标文件"
      open={open}
      onCancel={onCancel}
      footer={[
        <Button key="cancel" onClick={onCancel}>
          取消
        </Button>,
        <Button key="ok" type="primary" loading={busy} onClick={onOk}>
          确认上传
        </Button>,
      ]}
      destroyOnHidden
      width={640}
    >
      <div className="audit-check-type-row">
        <div className="audit-check-type-label">选择质检类型</div>
        <div className="audit-check-type-cards">
          <button
            type="button"
            className={`audit-type-card ${checkTypes.includes('content') ? 'is-active' : ''}`}
            onClick={() => onToggleType('content')}
          >
            <div className="title">内容质检</div>
            <div className="desc">对比招标要求，识别错漏、不一致与规范性问题</div>
          </button>
          <button
            type="button"
            className={`audit-type-card ${checkTypes.includes('seal') ? 'is-active' : ''}`}
            onClick={() => onToggleType('seal')}
          >
            <div className="title">签章质检</div>
            <div className="desc">识别签章是否齐全、规范（多模态通道）</div>
          </button>
        </div>
      </div>
      <UploadDragger
        fileName={pendingFile?.name}
        emptyTitle="将投标文件拖拽至此区域，或点击添加"
        onPick={onPick}
      />
    </Modal>
  );
}
