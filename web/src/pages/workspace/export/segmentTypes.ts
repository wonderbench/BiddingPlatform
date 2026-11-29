import type { ExportOptions } from '../../../api/client';

/** 导出配置各分段共用的入参。 */
export type SegmentProps = {
  options: ExportOptions;
  /** 仅显式盲评/匿名化开关锁定字段 */
  blind: boolean;
  onPatchOptions: (patch: Partial<ExportOptions>) => void;
};
