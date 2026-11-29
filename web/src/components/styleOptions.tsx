import {
  AppstoreOutlined,
  ExperimentOutlined,
  HighlightOutlined,
  SafetyCertificateOutlined,
  ThunderboltOutlined,
} from '@ant-design/icons';
import type { ReactNode } from 'react';

/** 与 CatalogConfigModal / 后端风格码值对齐（存值不带「型」） */
export const STYLE_OPTS: {
  value: string;
  label: string;
  desc: string;
  icon: ReactNode;
}[] = [
  { value: '通用', label: '通用型', desc: '均衡规范通用结构', icon: <AppstoreOutlined /> },
  { value: '简洁', label: '简洁型', desc: '精简表达突出重点', icon: <HighlightOutlined /> },
  { value: '专业', label: '专业型', desc: '行业术语专业表达', icon: <ExperimentOutlined /> },
  { value: '拆解', label: '拆解型', desc: '优势导向强竞争性', icon: <ThunderboltOutlined /> },
  { value: '承诺', label: '承诺型', desc: '严谨精密结构清晰', icon: <SafetyCertificateOutlined /> },
];
