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

const ROAD_ORG_NOISE =
  /公路事业发展中心|公路管理局|公路管理处|公路分局|公路局|交通运输厅公路|交通厅公路/g;
const ROAD_OBJECT = /公路|道路|路面|路基|国省道|快速路|高架|匝道/;

/** 取文件名/首行 + 末行（多为方案名），避免概况正文排斥条款中的裸「监理」误伤 */
function titleishHint(hint: string): string {
  const parts = hint
    .split('\n')
    .map((s) => s.trim())
    .filter(Boolean);
  if (parts.length <= 2) return hint;
  return `${parts[0]}\n${parts[parts.length - 1]}`;
}

export function guessBiz(hint: string): EngineeringIndustryType {
  const n = hint;
  const titleish = titleishHint(n);
  // 与后端 structure._guess_biz_type 对齐：细类优先，弱词收紧
  if (/监理/.test(titleish)) return EngineeringIndustry.监理检测;
  if (/试验检测|检测服务|检验检测|监测服务|健康监测|在线监测|安全监测/.test(titleish)) {
    return EngineeringIndustry.监理检测;
  }
  if (/监督检查|第三方检查/.test(n)) return EngineeringIndustry.监理检测;
  if (/养护/.test(n)) return EngineeringIndustry.道路养护;
  const roadHint = n.replace(ROAD_ORG_NOISE, ' ');
  const hasRoad = ROAD_OBJECT.test(roadHint);
  const hasStrongBridge = /桥梁工程|隧道工程|桥隧|大桥|特大桥|公路隧道|城市隧道/.test(n);
  // 弱桥隧：仅看标题侧，且标题侧无道路对象
  const titleRoad = ROAD_OBJECT.test(titleish.replace(ROAD_ORG_NOISE, ' '));
  const hasWeakBridgeTitle = /桥梁|隧道/.test(titleish);
  if (hasStrongBridge || (hasWeakBridgeTitle && !titleRoad)) {
    return EngineeringIndustry.桥梁隧道;
  }
  if (/市政|管网|环卫|给水|污水|综合管廊|雨污水|排水管网|给排水工程|园林绿化|绿化工程/.test(n)) {
    return EngineeringIndustry.市政工程;
  }
  if (/房建|装修|房屋|住宅|办公楼|教学楼|宿舍楼|综合楼|楼宇|建筑工程|房屋建筑/.test(n)) {
    return EngineeringIndustry.房建工程;
  }
  if (/工程监理|监理服务|监理项目/.test(n)) return EngineeringIndustry.监理检测;
  if (hasRoad) return EngineeringIndustry.道路工程;
  return EngineeringIndustry.其他;
}

/** 监理检测子型：与后端 structure._guess_supervision_subtype 对齐的轻量版 */
export function guessSubtype(hint: string): SupervisionTestingSubtypeType {
  const n = hint;
  const hitSup = /监理服务|工程监理|监理项目/.test(n) || (/监理/.test(n) && !/监督检查|第三方检查/.test(n));
  const hitTest = /试验检测|检测服务|检测项目|检测工程|监督检查|第三方检查|安全监督检查/.test(n);
  const hitMon = /监测服务|监测项目|监测工程/.test(n);
  const hits = [hitSup, hitTest, hitMon].filter(Boolean).length;
  if (hits >= 2) return SupervisionTestingSubtype.组合;
  if (hitTest && !hitSup) return SupervisionTestingSubtype.检测;
  if (hitMon && !hitSup) return SupervisionTestingSubtype.监测;
  return SupervisionTestingSubtype.监理;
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
