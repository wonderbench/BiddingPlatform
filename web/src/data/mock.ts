import type { EngineeringIndustry } from '../api/generated/models/engineeringIndustry';

export type BidStage = 'extract' | 'plan' | 'outline' | 'write' | 'export';

export interface BidProject {
  id: string;
  title: string;
  bizType: EngineeringIndustry | string;
  stage: BidStage;
  updatedAt: string;
}

export const STAGE_LABEL: Record<BidStage, string> = {
  extract: '提取',
  plan: '规划',
  outline: '目录',
  write: '正文',
  export: '导出',
};

export const STAGE_ROUTE: Record<BidStage, string> = {
  extract: 'extract',
  plan: 'plan',
  outline: 'outline',
  write: 'write',
  export: 'export',
};
