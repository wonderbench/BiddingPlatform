import {
  EngineeringIndustry,
  type EngineeringIndustry as EngineeringIndustryType,
} from '../../../api/generated/models/engineeringIndustry';
import {
  SupervisionTestingSubtype,
  type SupervisionTestingSubtype as SupervisionTestingSubtypeType,
} from '../../../api/generated/models/supervisionTestingSubtype';

export type { EngineeringIndustryType, SupervisionTestingSubtypeType };
export { EngineeringIndustry, SupervisionTestingSubtype };

/** 工程类别：与 OpenAPI EngineeringIndustry 对齐 */
export const bizOptions: { key: EngineeringIndustryType; label: string }[] = (
  Object.values(EngineeringIndustry) as EngineeringIndustryType[]
).map((key) => ({ key, label: key }));

export const subtypeOptions: { key: SupervisionTestingSubtypeType; label: string }[] = (
  Object.values(SupervisionTestingSubtype) as SupervisionTestingSubtypeType[]
).map((key) => ({ key, label: key }));

export function guessBiz(hint: string): EngineeringIndustryType {
  const n = hint;
  // 细类优先：监理/养护/桥隧/市政/房建，再落到道路工程
  if (/监理/.test(n)) return EngineeringIndustry.监理检测;
  if (/养护/.test(n)) return EngineeringIndustry.道路养护;
  if (/桥梁|隧道/.test(n)) return EngineeringIndustry.桥梁隧道;
  if (/市政|管网|排水|环卫|绿化|给水|污水/.test(n)) return EngineeringIndustry.市政工程;
  if (/房建|建筑|装修|房屋|住宅|办公楼/.test(n)) return EngineeringIndustry.房建工程;
  if (/公路|道路|路面|路基/.test(n)) return EngineeringIndustry.道路工程;
  return EngineeringIndustry.其他;
}

export function coerceBizKey(raw: unknown): EngineeringIndustryType | null {
  if (typeof raw !== 'string') return null;
  const allowed = Object.values(EngineeringIndustry) as string[];
  if (allowed.includes(raw)) return raw as EngineeringIndustryType;
  // 最小历史兼容：不把「工程」静默迁为道路工程
  const legacy: Record<string, EngineeringIndustryType> = {
    服务: EngineeringIndustry.其他,
    货物: EngineeringIndustry.其他,
    监理: EngineeringIndustry.监理检测,
    IT信息: EngineeringIndustry.其他,
    信息化: EngineeringIndustry.其他,
  };
  return legacy[raw] ?? null;
}

export function coerceSubtype(raw: unknown): SupervisionTestingSubtypeType | null {
  if (typeof raw !== 'string') return null;
  const allowed = Object.values(SupervisionTestingSubtype) as string[];
  return allowed.includes(raw) ? (raw as SupervisionTestingSubtypeType) : null;
}
