import { Button, Space } from 'antd';

interface FormActionsProps {
  onReset?: () => void;
  onSave?: () => void;
  saving?: boolean;
}

export function FormActions({ onReset, onSave, saving }: FormActionsProps) {
  return (
    <div className="ent-form-actions">
      <Space size={12}>
        <Button onClick={onReset}>重置</Button>
        <Button type="primary" onClick={onSave} loading={saving}>
          保存
        </Button>
      </Space>
    </div>
  );
}
