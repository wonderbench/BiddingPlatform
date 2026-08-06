import { Button, Space } from 'antd';
import type { ReactNode } from 'react';

interface StickyActionsProps {
  left?: ReactNode;
  right?: ReactNode;
  onPrev?: () => void;
  onSave?: () => void;
  onNext?: () => void;
  nextText?: string;
  nextDisabled?: boolean;
  saveLoading?: boolean;
}

export function StickyActions({
  left,
  right,
  onPrev,
  onSave,
  onNext,
  nextText = '下一步',
  nextDisabled,
  saveLoading,
}: StickyActionsProps) {
  return (
    <div className="sticky-actions">
      <div>{left}</div>
      <Space>
        {right}
        {onPrev ? <Button onClick={onPrev}>上一步</Button> : null}
        {onSave ? (
          <Button loading={saveLoading} onClick={onSave}>
            保存
          </Button>
        ) : null}
        {onNext ? (
          <Button type="primary" disabled={nextDisabled} onClick={onNext}>
            {nextText}
          </Button>
        ) : null}
      </Space>
    </div>
  );
}
