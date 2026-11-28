import { Input, Radio, Space, Switch } from 'antd';
import { SectionBar } from '../../../layouts/WritingShell';
import { bizOptions, EngineeringIndustry, type EngineeringIndustryType, subtypeOptions } from './bizIndustry';
import type { EntryDraft } from './useEntryDraft';

/** 方案类型选择与智能识别开关 */
export function BizTypeSection({
  d,
  runRecognize,
  selectBiz,
}: {
  d: EntryDraft;
  runRecognize: () => void;
  selectBiz: (key: EngineeringIndustryType) => void;
}) {
  const {
    bizKey,
    bizSubtype,
    setBizSubtype,
    bizDetail,
    setBizDetail,
    detectedBiz,
    detectedSubtype,
    bizAutoRecognize,
    setBizAutoRecognize,
    title,
    fileName,
    overview,
  } = d;
  return (
    <section className="wc-block">
      <SectionBar
        title="方案类型"
        extra={
          <Space size={8} align="center">
            <span style={{ fontSize: 13, color: 'var(--color-text-secondary)' }}>
              智能识别
            </span>
            <Switch
              size="small"
              checked={bizAutoRecognize}
              disabled={!fileName && !overview.trim() && !title.trim()}
              onChange={(checked) => {
                setBizAutoRecognize(checked);
                if (checked) runRecognize();
              }}
            />
          </Space>
        }
      />
      <div className="biz-type-row extract-biz-row">
        {bizOptions.map((item) => {
          const active = bizKey === item.key;
          return (
            <button
              key={item.key}
              type="button"
              className={`biz-type-card ${active ? 'is-active' : ''}`}
              onClick={() => selectBiz(item.key)}
            >
              {item.label}
            </button>
          );
        })}
      </div>
      {detectedBiz ? (
        <div
          style={{
            marginTop: 8,
            fontSize: 13,
            color: 'var(--color-text-secondary)',
          }}
        >
          系统建议：{detectedBiz}
          {detectedSubtype ? ` / ${detectedSubtype}` : ''}
          {bizKey && detectedBiz !== bizKey ? '（与当前选择不同，以手选为准）' : ''}
        </div>
      ) : null}
      {bizKey === EngineeringIndustry.监理检测 ? (
        <div style={{ marginTop: 12 }}>
          <Radio.Group
            value={bizSubtype || undefined}
            onChange={(e) => setBizSubtype(e.target.value)}
            optionType="button"
            options={subtypeOptions.map((s) => ({ label: s.label, value: s.key }))}
          />
        </div>
      ) : null}
      {bizKey === EngineeringIndustry.其他 ? (
        <div style={{ marginTop: 12 }}>
          <Input
            value={bizDetail}
            placeholder="请填写具体工程/服务类别（1–80 字）"
            maxLength={80}
            showCount
            onChange={(e) => setBizDetail(e.target.value)}
          />
        </div>
      ) : null}
    </section>
  );
}
