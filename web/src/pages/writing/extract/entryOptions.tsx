import {
  ExperimentOutlined,
  FastForwardOutlined,
  RocketOutlined,
  ThunderboltOutlined,
  TrophyOutlined,
} from '@ant-design/icons';
import type { ReactNode } from 'react';
import { EngineeringIndustry } from './bizIndustry';

export const extractModes: {
  key: 'light' | 'quality';
  title: string;
  desc: string;
  icon: ReactNode;
}[] = [
  {
    key: 'light',
    title: '轻量识别',
    desc: '速度快，适合常规招文快速提取关键字段。',
    icon: <FastForwardOutlined />,
  },
  {
    key: 'quality',
    title: '高质量识别',
    desc: '更完整解析条款与清单，适合复杂标书。',
    icon: <ExperimentOutlined />,
  },
];

export const modelOptions: {
  key: 'standard' | 'flagship' | 'expert';
  title: string;
  desc: string;
  icon: ReactNode;
}[] = [
  {
    key: 'standard',
    title: '标准模型',
    desc: '稳定均衡，满足多数技术标写作场景。',
    icon: <ThunderboltOutlined />,
  },
  {
    key: 'flagship',
    title: '旗舰模型',
    desc: '更深逻辑与评分响应，提升方案专业度。',
    icon: <RocketOutlined />,
  },
  {
    key: 'expert',
    title: '专家模型',
    desc: '行业专家级表达，适合高竞争项目。',
    icon: <TrophyOutlined />,
  },
];

export const basisModes = [
  '按技术评分项',
  '按技术标目录要求',
  '按已有目录生成',
  '按分部分项',
] as const;

export type BasisMode = (typeof basisModes)[number];

export const techDirEmptyHint =
  '暂未抽到技术标目录模板要求（与招文总目录不同）。可手动补录，或高质量解析后由 LLM 补抽。';
export const existingTocHint = '可粘贴已有技术标目录，或点「提取已有目录」智能整理';
export const boqEmptyHint = '暂无工程量清单，请从招标文件或附件提取';
/** 监理/检测：源文件常无清单，空结果不一定是抽取失败 */
export const boqEmptyHintSupervision =
  '源文件通常不含工程量清单明细；若采购包另附清单，请用「从附件提取」上传，或手动补录';
export const partBasisHint =
  '展示清单草稿，可手改为分部分项目录；清单→自动成章属后续能力（P2）';

export function boqEmptyHintForBiz(bizKey: string): string {
  if (bizKey === EngineeringIndustry.监理检测 || bizKey.includes('监理')) {
    return boqEmptyHintSupervision;
  }
  return boqEmptyHint;
}
