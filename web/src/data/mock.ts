export type BidStage = 'extract' | 'plan' | 'outline' | 'write' | 'export';
export type BizType = '工程' | '货物' | '服务' | '信息化' | '其他';

export interface BidProject {
  id: string;
  title: string;
  bizType: BizType;
  stage: BidStage;
  progress: number;
  chapterDone: number;
  chapterTotal: number;
  wordCount: number;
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
