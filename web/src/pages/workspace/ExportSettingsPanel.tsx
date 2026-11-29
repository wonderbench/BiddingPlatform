import { Button, Checkbox, Collapse, Form, Segmented, Switch, Typography } from 'antd';
import { useState } from 'react';
import type { ExportOptions, ExportPreflightPublic, ExportProfile } from '../../api/client';
import { PROFILE_META } from './exportPresets';
import { canStartExport } from '../../utils/qcFindings';
import { ExportBodySegment } from './export/ExportBodySegment';
import { ExportGateAlerts } from './export/ExportGateAlerts';
import { ExportPageSegment } from './export/ExportPageSegment';
import { ExportTableSegment } from './export/ExportTableSegment';
import { ExportTocSegment } from './export/ExportTocSegment';
import styles from './ExportPage.module.css';

type SegmentKey = 'body' | 'toc' | 'page' | 'table';

type Props = {
  profile: ExportProfile;
  options: ExportOptions;
  preflight: ExportPreflightPublic | null;
  preflightLoading: boolean;
  preflightFailed: boolean;
  saveAsPrefs: boolean;
  allowImagePlaceholder: boolean;
  acknowledgeQcErrors: boolean;
  exporting: boolean;
  savingPrefs: boolean;
  onApplyProfile: (next: ExportProfile) => void;
  onRestoreFormalDefaults: () => void;
  onPatchOptions: (patch: Partial<ExportOptions>) => void;
  onSaveAsPrefsChange: (checked: boolean) => void;
  onAllowImagePlaceholderChange: (checked: boolean) => void;
  onAcknowledgeQcErrorsChange: (checked: boolean) => void;
  onStartExport: () => void;
  onSavePrefsOnly: () => void;
  onRetryPreflight: () => void;
};

export function ExportSettingsPanel({
  profile,
  options,
  preflight,
  preflightLoading,
  preflightFailed,
  saveAsPrefs,
  allowImagePlaceholder,
  acknowledgeQcErrors,
  exporting,
  savingPrefs,
  onApplyProfile,
  onRestoreFormalDefaults,
  onPatchOptions,
  onSaveAsPrefsChange,
  onAllowImagePlaceholderChange,
  onAcknowledgeQcErrorsChange,
  onStartExport,
  onSavePrefsOnly,
  onRetryPreflight,
}: Props) {
  const [segment, setSegment] = useState<SegmentKey>('body');
  // 仅显式盲评/匿名化开关锁定字段；profile=blind 现为「自定义配置」可编辑
  const blind = options.blind_mode === true;
  const imageIssues = preflight?.image_issues ?? [];
  const qcErrorCount = preflight?.qc_error_count ?? 0;
  const baseReady =
    Boolean(preflight) &&
    !preflightFailed &&
    !preflightLoading &&
    Boolean(preflight?.checks?.find((c) => c.id === 'outline')?.ok) &&
    Boolean(preflight?.checks?.find((c) => c.id === 'content')?.ok);
  const exportDisabled =
    exporting ||
    preflightLoading ||
    preflightFailed ||
    !preflight ||
    !canStartExport({
      canExport: preflight.can_export ?? true,
      baseReady,
      imageIssueCount: imageIssues.length,
      allowImagePlaceholder,
      qcErrorCount,
      acknowledgeQcErrors,
    });
  const segmentProps = { options, blind, onPatchOptions };

  return (
    <div className={`card panel ${styles.configPanel}`}>
      <div className={`section-title ${styles.configHeader}`}>导出配置</div>

      <div className={styles.configScroll}>
        <div className={styles.presetGrid}>
          {(Object.keys(PROFILE_META) as ExportProfile[]).map((key) => {
            const meta = PROFILE_META[key];
            const active = profile === key;
            return (
              <button
                key={key}
                type="button"
                className={`${styles.presetCard} ${active ? styles.presetCardActive : ''}`}
                onClick={() => onApplyProfile(key)}
              >
                <div className={styles.presetTitle}>{meta.title}</div>
                <div className={styles.presetDesc}>{meta.desc}</div>
              </button>
            );
          })}
        </div>

        <ExportGateAlerts
          preflight={preflight}
          preflightFailed={preflightFailed}
          blind={blind}
          allowImagePlaceholder={allowImagePlaceholder}
          acknowledgeQcErrors={acknowledgeQcErrors}
          onAllowImagePlaceholderChange={onAllowImagePlaceholderChange}
          onAcknowledgeQcErrorsChange={onAcknowledgeQcErrorsChange}
          onRetryPreflight={onRetryPreflight}
        />

        <Segmented<SegmentKey>
          block
          size="small"
          className={styles.segmented}
          value={segment}
          onChange={setSegment}
          options={[
            { label: '正文', value: 'body' },
            { label: '目录', value: 'toc' },
            { label: '页面', value: 'page' },
            { label: '表格', value: 'table' },
          ]}
        />

        <Form layout="vertical" size="small" className={styles.segmentForm}>
          {segment === 'body' ? <ExportBodySegment {...segmentProps} /> : null}
          {segment === 'toc' ? <ExportTocSegment {...segmentProps} /> : null}
          {segment === 'page' ? <ExportPageSegment {...segmentProps} /> : null}
          {segment === 'table' ? <ExportTableSegment {...segmentProps} /> : null}
        </Form>

        <Collapse
          size="small"
          className={styles.moreCollapse}
          items={[
            {
              key: 'more',
              label: '更多版式（后续）',
              children: (
                <ul className={styles.comingList}>
                  <li>
                    <Switch
                      checked={options.cover_enabled === true}
                      onChange={(cover_enabled) => onPatchOptions({ cover_enabled })}
                    />{' '}
                    项目名封面页
                  </li>
                  <li>
                    <Switch disabled checked={false} /> 页眉背景图{' '}
                    <Typography.Text type="secondary">即将完善</Typography.Text>
                  </li>
                  <li>
                    <Switch disabled checked={false} /> 图片画框{' '}
                    <Typography.Text type="secondary">即将完善</Typography.Text>
                  </li>
                  <li>
                    <Switch disabled checked={false} /> 布局框架 / 模板市场{' '}
                    <Typography.Text type="secondary">即将完善</Typography.Text>
                  </li>
                </ul>
              ),
            },
          ]}
        />
      </div>

      <div className={styles.configActions}>
        <Checkbox checked={saveAsPrefs} onChange={(e) => onSaveAsPrefsChange(e.target.checked)}>
          导出时保存为项目偏好
        </Checkbox>
        <div className={styles.actionButtons}>
          <Button
            type="primary"
            loading={exporting || preflightLoading}
            disabled={exportDisabled}
            onClick={onStartExport}
          >
            开始导出
          </Button>
          <Button loading={savingPrefs} onClick={onSavePrefsOnly}>
            仅保存偏好
          </Button>
          <Button
            onClick={onRestoreFormalDefaults}
            title="丢弃本项目旧偏好，恢复当前方案的正式默认版式"
          >
            恢复正式默认
          </Button>
        </div>
      </div>
    </div>
  );
}
