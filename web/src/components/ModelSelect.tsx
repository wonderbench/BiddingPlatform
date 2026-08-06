import { Select } from 'antd';
import type { CSSProperties } from 'react';
import type { ProviderPublic } from '../api/client';

interface ModelSelectProps {
  providers?: ProviderPublic[];
  value?: string;
  onChange?: (v: string) => void;
  style?: CSSProperties;
  placeholder?: string;
  size?: 'large' | 'middle' | 'small';
  variant?: 'outlined' | 'borderless' | 'filled';
}

export function ModelSelect({
  providers = [],
  value,
  onChange,
  style,
  placeholder = '选择模型',
  size,
  variant,
}: ModelSelectProps) {
  const options = providers
    .filter((p) => p.enabled)
    .flatMap((p) =>
      p.models
        .filter((m) => m.enabled)
        .map((m) => ({
          label: m.display_name,
          value: `${p.id}:${m.id}`,
        })),
    );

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
