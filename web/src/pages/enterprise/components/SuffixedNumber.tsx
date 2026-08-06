import { Input, InputNumber, Space } from 'antd';
import type { InputNumberProps } from 'antd';

interface SuffixedNumberProps extends Omit<InputNumberProps, 'addonAfter'> {
  suffix: string;
  suffixWidth?: number;
}

/** Ant Design 6: prefer Space.Compact over InputNumber addonAfter */
export function SuffixedNumber({
  suffix,
  suffixWidth = 56,
  style,
  ...rest
}: SuffixedNumberProps) {
  return (
    <Space.Compact style={{ width: '100%', ...style }}>
      <InputNumber {...rest} style={{ width: '100%' }} />
      <Input
        style={{ width: suffixWidth, textAlign: 'center', pointerEvents: 'none' }}
        value={suffix}
        tabIndex={-1}
        readOnly
      />
    </Space.Compact>
  );
}
