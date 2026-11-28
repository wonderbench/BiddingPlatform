import { Button, Input, Modal } from 'antd';
import type { EntryDraft } from './useEntryDraft';

/** 提取已有目录弹窗：粘贴纯文本后智能整理 */
export function ExistingTocModal({
  d,
  runExistingTocExtract,
}: {
  d: EntryDraft;
  runExistingTocExtract: () => Promise<void>;
}) {
  const {
    existingTocModalOpen,
    setExistingTocModalOpen,
    existingTocPaste,
    setExistingTocPaste,
    existingTocExtracting,
  } = d;
  return (
    <Modal
      title="提取已有目录"
      open={existingTocModalOpen}
      onCancel={() => !existingTocExtracting && setExistingTocModalOpen(false)}
      width={720}
      destroyOnClose
      footer={[
        <Button
          key="cancel"
          disabled={existingTocExtracting}
          onClick={() => setExistingTocModalOpen(false)}
        >
          取消
        </Button>,
        <Button
          key="ok"
          type="primary"
          loading={existingTocExtracting}
          onClick={() => void runExistingTocExtract()}
        >
          智能提取
        </Button>,
      ]}
    >
      <p className="meta" style={{ marginBottom: 8 }}>
        注意：可将已有目录粘贴到以下输入框，仅支持纯文本粘贴；智能提取后将覆盖当前「按已有目录生成」内容。
      </p>
      <Input.TextArea
        rows={14}
        value={existingTocPaste}
        onChange={(e) => setExistingTocPaste(e.target.value)}
        placeholder="将您需要解析的已有目录粘贴到此处"
        maxLength={100000}
        showCount
      />
    </Modal>
  );
}
