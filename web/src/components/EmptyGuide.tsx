import { Button, Empty } from 'antd';
import type { ReactNode } from 'react';

interface EmptyGuideProps {
  description: string;
  primaryText: string;
  onPrimary: () => void;
  secondaryText?: string;
  onSecondary?: () => void;
  icon?: ReactNode;
}

export function EmptyGuide({
  description,
  primaryText,
  onPrimary,
  secondaryText,
  onSecondary,
  icon,
}: EmptyGuideProps) {
  return (
    <Empty
      image={icon ?? Empty.PRESENTED_IMAGE_SIMPLE}
      description={description}
      style={{ padding: '48px 0' }}
    >
      <Button type="primary" onClick={onPrimary}>
        {primaryText}
      </Button>
      {secondaryText && onSecondary ? (
        <Button style={{ marginLeft: 8 }} onClick={onSecondary}>
          {secondaryText}
        </Button>
      ) : null}
    </Empty>
  );
}
