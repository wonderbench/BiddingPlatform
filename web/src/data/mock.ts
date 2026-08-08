export type BidStage = 'extract' | 'plan' | 'outline' | 'write' | 'export';
export type BizType =
  | '道路工程'
  | '道路养护'
  | '市政工程'
  | '桥梁隧道'
  | '房建工程'
  | '监理检测'
  | '其他';

export interface BidProject {
  id: string;
  title: string;
  bizType: BizType;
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
