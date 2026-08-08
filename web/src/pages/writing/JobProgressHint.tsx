import { Button, Space } from 'antd';

type Props = {
  text: string;
  onCancel?: () => void;
  cancelLabel?: string;
};

/** 生成中底栏提示 + 可选取消，供规划/目录复用。 */
export function JobProgressHint({ text, onCancel, cancelLabel = '取消生成' }: Props) {
  return (
    <Space>
      <span className="meta">{text}</span>
      {onCancel ? (
        <Button danger onClick={onCancel}>
          {cancelLabel}
        </Button>
      ) : null}
    </Space>
  );
}
