import { Select } from 'antd';
import type { CSSProperties } from 'react';
import { mockProviders } from '../data/mock';

const options = mockProviders.flatMap((p) =>
  p.models
    .filter((m) => m.enabled)
    .map((m) => ({
      label: m.label,
      value: `${p.id}:${m.id}`,
    })),
);

interface ModelSelectProps {
  value?: string;
  onChange?: (v: string) => void;
  style?: CSSProperties;
  placeholder?: string;
  size?: 'large' | 'middle' | 'small';
  variant?: 'outlined' | 'borderless' | 'filled';
}

export function ModelSelect({
  value,
  onChange,
  style,
  placeholder = '选择模型',
  size,
  variant,
}: ModelSelectProps) {
  return (
    <Select
      options={options}
      value={value}
      onChange={onChange}
      size={size}
      variant={variant}
      style={{ minWidth: 220, ...style }}
      placeholder={placeholder}
      allowClear
    />
  );
}
