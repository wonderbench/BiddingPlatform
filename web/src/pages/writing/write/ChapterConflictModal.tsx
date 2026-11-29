import { Button, Input, Modal } from 'antd';
import styles from './ChapterEditGuard.module.css';

/** 保存遇到版本冲突：保留用户文本供复制，再选择重新载入最新内容。 */
export function ChapterConflictModal({
  open,
  message,
  localContent,
  reloading,
  onReload,
  onClose,
}: {
  open: boolean;
  message: string;
  localContent: string;
  reloading: boolean;
  onReload: () => void;
  onClose: () => void;
}) {
  return (
    <Modal
      title="保存冲突"
      open={open}
      onCancel={onClose}
      footer={[
        <Button key="close" onClick={onClose}>
          稍后处理
        </Button>,
        <Button key="reload" type="primary" loading={reloading} onClick={onReload}>
          重新载入最新内容
        </Button>,
      ]}
    >
      <div>{message}</div>
      <div>重新载入会用服务端最新内容替换当前编辑区，请先复制下方你的文本。</div>
      <Input.TextArea
        className={styles.conflictText}
        value={localContent}
        readOnly
        rows={8}
        aria-label="你未保存的内容"
      />
    </Modal>
  );
}
