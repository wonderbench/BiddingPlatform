import { UploadOutlined } from '@ant-design/icons';
import { App, Button, Input, Modal, Upload } from 'antd';
import { useState } from 'react';
import { importProposalMarkdown } from '../../../api/client';

type ImportProposalButtonProps = {
  projectId: string;
  disabled?: boolean;
  onImported: () => void;
};

/** 已有方案扩写：按标题映射叶子章节并锁定原文。 */
export function ImportProposalButton({
  projectId,
  disabled,
  onImported,
}: ImportProposalButtonProps) {
  const { message, modal } = App.useApp();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [text, setText] = useState('');

  const run = async (content: string) => {
    if (!content.trim()) {
      message.warning('请粘贴或上传已有方案 Markdown');
      return;
    }
    setBusy(true);
    try {
      const result = await importProposalMarkdown(projectId, content);
      setOpen(false);
      setText('');
      onImported();
      const unmatched = result.unmatched.length
        ? `；未匹配 ${result.unmatched.length} 节进待处理`
        : '';
      message.success(`已锁定 ${result.matched} 节原文${unmatched}`);
      if (result.unmatched.length) {
        modal.info({
          title: '未匹配目录的章节',
          content: result.unmatched.slice(0, 20).join('、'),
        });
      }
    } catch (err) {
      message.error(err instanceof Error ? err.message : '导入失败');
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <Button icon={<UploadOutlined />} disabled={disabled} onClick={() => setOpen(true)}>
        导入成稿
      </Button>
      <Modal
        title="导入已有方案"
        open={open}
        onCancel={() => setOpen(false)}
        onOk={() => void run(text)}
        confirmLoading={busy}
        okText="映射并锁定"
      >
        <p style={{ color: 'var(--color-text-secondary)', marginBottom: 8 }}>
          按标题匹配目录叶子；匹配章节锁定原文，AI 只填空白。未匹配标题进入待处理。
        </p>
        <Upload
          accept=".md,.markdown,.txt"
          showUploadList={false}
          beforeUpload={(file) => {
            void file.text().then((raw) => {
              setText(raw);
              message.success(file.name);
            });
            return Upload.LIST_IGNORE;
          }}
        >
          <Button size="small">选择 Markdown</Button>
        </Upload>
        <Input.TextArea
          value={text}
          onChange={(e) => setText(e.target.value)}
          rows={10}
          style={{ marginTop: 8, fontFamily: 'var(--font-mono)', fontSize: 12 }}
        />
      </Modal>
    </>
  );
}
