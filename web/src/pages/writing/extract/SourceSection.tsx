import { Alert, Upload } from 'antd';
import { FileWordOutlined, InboxOutlined } from '@ant-design/icons';
import { SectionBar } from '../../../layouts/WritingShell';
import { AddendumUpload } from './AddendumUpload';
import { ParseModulesBar } from './ParseModulesBar';
import { buildParseBanner } from './parseQuality';
import type { EntryDraft } from './useEntryDraft';

/** 招标文件上传区与解析状态提示 */
export function SourceSection({
  d,
  parseBanner,
  onUpload,
}: {
  d: EntryDraft;
  parseBanner: ReturnType<typeof buildParseBanner>;
  onUpload: (file: File) => false | string;
}) {
  const {
    projectId,
    creating,
    fileName,
    sourceKind,
    sourceFileId,
    recognizing,
    extracted,
    parseError,
    parsePreview,
  } = d;
  return (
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
      {projectId && sourceFileId ? <AddendumUpload projectId={projectId} /> : null}
    </section>
  );
}
