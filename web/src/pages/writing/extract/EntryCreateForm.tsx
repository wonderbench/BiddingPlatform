import { Button, Input, Radio } from 'antd';
import { bizOptions, EngineeringIndustry, type EngineeringIndustryType, subtypeOptions } from './bizIndustry';
import type { EntryDraft } from './useEntryDraft';

import { WritingCreatePipeline } from '../WritingCreatePipeline';
import createStyles from '../WritingEntryCreate.module.css';
/** /bids/new：最小创建表单，用户确认后再建项目 */
export function EntryCreateForm({
  d,
  selectBiz,
  onCreateProject,
}: {
  d: EntryDraft;
  selectBiz: (key: EngineeringIndustryType) => void;
  onCreateProject: () => Promise<void>;
}) {
  const {
    creating,
    bizKey,
    bizSubtype,
    setBizSubtype,
    bizDetail,
    setBizDetail,
    title,
    setTitle,
  } = d;
  return (
    <div className={`writing-page writing-entry ${createStyles.page}`}>
      <div className={createStyles.cardWrap}>
        <section className={`wc-block ${createStyles.createCard}`}>
          <h2 className={createStyles.title}>创建标书方案</h2>
          <div className={createStyles.body}>
            <Input
              value={title}
              placeholder="方案名称"
              maxLength={200}
              onChange={(e) => setTitle(e.target.value)}
            />
            <Radio.Group
              value={bizKey || undefined}
              onChange={(e) => selectBiz(e.target.value)}
              optionType="button"
              options={bizOptions.map((b) => ({ label: b.label, value: b.key }))}
              className={createStyles.bizGroup}
            />
            {bizKey === EngineeringIndustry.监理检测 ? (
              <Radio.Group
                value={bizSubtype || undefined}
                onChange={(e) => setBizSubtype(e.target.value)}
                optionType="button"
                options={subtypeOptions.map((s) => ({ label: s.label, value: s.key }))}
              />
            ) : null}
            {bizKey === EngineeringIndustry.其他 ? (
              <Input
                value={bizDetail}
                placeholder="请填写具体工程/服务类别"
                maxLength={80}
                showCount
                onChange={(e) => setBizDetail(e.target.value)}
              />
            ) : null}
            <Button type="primary" size="large" loading={creating} onClick={() => void onCreateProject()}>
              创建并开始
            </Button>
          </div>
        </section>
      </div>
      <p className={createStyles.pipelineHint}>四步完成标书撰写</p>
      <WritingCreatePipeline />
    </div>
  );
}
