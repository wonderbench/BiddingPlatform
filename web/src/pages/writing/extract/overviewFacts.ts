export type OverviewFacts = {
  project_name?: string;
  project_no?: string;
  purchaser?: string;
  location?: string;
  lot?: string;
  scope?: string;
  scale?: string;
  duration?: string;
  budget?: string;
  standards?: string[];
  acceptance?: string[];
  mandatory_constraints?: string[];
};

const SCALAR_LABELS: { key: keyof OverviewFacts; label: string }[] = [
  { key: 'project_name', label: '项目名称' },
  { key: 'project_no', label: '项目编号' },
  { key: 'purchaser', label: '采购人' },
  { key: 'location', label: '建设地点' },
  { key: 'lot', label: '标段' },
  { key: 'scope', label: '建设范围' },
  { key: 'scale', label: '建设规模' },
  { key: 'duration', label: '工期' },
  { key: 'budget', label: '预算/限价' },
];

function stringField(raw: unknown): string | undefined {
  if (typeof raw !== 'string') return undefined;
  const t = raw.trim();
  return t || undefined;
}

function stringList(raw: unknown): string[] | undefined {
  if (!Array.isArray(raw)) return undefined;
  const items = raw.map((x) => String(x).trim()).filter(Boolean);
  return items.length ? items : undefined;
}

/** 从 overview.facts 读取结构化字段 */
export function parseOverviewFacts(ov: unknown): OverviewFacts | null {
  if (!ov || typeof ov !== 'object') return null;
  const factsRaw = (ov as Record<string, unknown>).facts;
  if (!factsRaw || typeof factsRaw !== 'object') return null;
  const f = factsRaw as Record<string, unknown>;
  const out: OverviewFacts = {};
  for (const { key } of SCALAR_LABELS) {
    const v = stringField(f[key]);
    if (v) {
      (out as Record<string, string>)[key] = v;
    }
  }
  const standards = stringList(f.standards);
  if (standards) out.standards = standards;
  const acceptance = stringList(f.acceptance);
  if (acceptance) out.acceptance = acceptance;
  const mandatory = stringList(f.mandatory_constraints);
  if (mandatory) out.mandatory_constraints = mandatory;
  return Object.keys(out).length ? out : null;
}

export function overviewFactsRows(facts: OverviewFacts): { label: string; value: string }[] {
  const rows: { label: string; value: string }[] = [];
  for (const { key, label } of SCALAR_LABELS) {
    const v = facts[key];
    if (typeof v === 'string' && v) rows.push({ label, value: v });
  }
  if (facts.standards?.length) {
    rows.push({ label: '技术标准', value: facts.standards.join('；') });
  }
  if (facts.acceptance?.length) {
    rows.push({ label: '验收要求', value: facts.acceptance.join('；') });
  }
  if (facts.mandatory_constraints?.length) {
    rows.push({ label: '硬性约束', value: facts.mandatory_constraints.join('；') });
  }
  return rows;
}
