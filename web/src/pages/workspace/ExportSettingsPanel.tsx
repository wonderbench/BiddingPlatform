import {
  Alert,
  Button,
  Checkbox,
  Collapse,
  Form,
  Input,
  InputNumber,
  Segmented,
  Select,
  Switch,
  Typography,
} from 'antd';
import { useState } from 'react';
import type { ExportOptions, ExportPreflightPublic, ExportProfile } from '../../api/client';
import type { HeadingStyleOptions } from '../../api/generated/models/headingStyleOptions';
import { PROFILE_META, patchMargins } from './exportPresets';
import { ExportQcGate } from './ExportQcGate';
import { canStartExport } from '../../utils/qcFindings';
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

const FONT_OPTIONS = ['宋体', '黑体', '仿宋', '楷体'].map((v) => ({ value: v, label: v }));
const HEADING_FONT_OPTIONS = [
  { value: '', label: '同正文' },
  ...FONT_OPTIONS,
];

function HeadingRow({
  label,
  value,
  blind,
  onChange,
}: {
  label: string;
  value: HeadingStyleOptions | undefined;
  blind: boolean;
  onChange: (next: HeadingStyleOptions) => void;
}) {
  return (
    <div className={styles.headingRow}>
      <Typography.Text className={styles.headingLabel}>{label}</Typography.Text>
      <Select
        size="small"
        disabled={blind}
        value={value?.font_cn ?? ''}
        options={HEADING_FONT_OPTIONS}
        onChange={(v) => onChange({ ...value, font_cn: v ? (v as HeadingStyleOptions['font_cn']) : null })}
      />
      <InputNumber
        size="small"
        min={9}
        max={42}
        style={{ width: '100%' }}
        value={value?.size_pt ?? undefined}
        onChange={(v) => onChange({ ...value, size_pt: Number(v) || null })}
      />
      <Select
        size="small"
        value={value?.align ?? 'left'}
        options={[
          { value: 'left', label: '左' },
          { value: 'center', label: '中' },
        ]}
        onChange={(align) => onChange({ ...value, align })}
      />
    </div>
  );
}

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
  const hasImageIssues = imageIssues.length > 0;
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
  const hs = options.heading_styles;
  const ts = options.table_style;
  const blindHits = preflight?.blind_hits ?? [];
  const scoreCoverageWarn = preflight?.checks?.find((c) => c.id === 'score_coverage' && !c.ok);
  const emptyChaptersHint = preflight?.checks?.find(
    (c) => c.id === 'empty_chapters' && c.message.includes('无正文'),
  );
  const imagesCheck = preflight?.checks?.find((c) => c.id === 'images' && !c.ok);

  const patchHeading = (key: 'h1' | 'h2' | 'h3', next: HeadingStyleOptions) => {
    onPatchOptions({ heading_styles: { [key]: next } });
  };

  const patchMarginSide = (
    side: 'margin_top_mm' | 'margin_bottom_mm' | 'margin_left_mm' | 'margin_right_mm',
    value: number,
  ) => {
    onPatchOptions(patchMargins(options, { [side]: value }));
  };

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

        {preflightFailed ? (
          <Alert
            className={styles.gateAlert}
            type="error"
            showIcon
            message="导出预检加载失败"
            action={
              <Button size="small" onClick={onRetryPreflight}>
                重试
              </Button>
            }
          />
        ) : null}

        {scoreCoverageWarn ? (
          <Alert
            className={styles.gateAlert}
            type="warning"
            showIcon
            message={scoreCoverageWarn.message}
          />
        ) : null}

        {emptyChaptersHint ? (
          <Alert
            className={styles.gateAlert}
            type="warning"
            showIcon
            message={emptyChaptersHint.message}
          />
        ) : null}

        {hasImageIssues ? (
          <Alert
            className={styles.gateAlert}
            type="error"
            showIcon
            message={imagesCheck?.message || `正文含 ${imageIssues.length} 处失效图片，默认阻断导出`}
            description={
              <div>
                <ul style={{ margin: '8px 0', paddingLeft: 18 }}>
                  {imageIssues.slice(0, 8).map((issue) => (
                    <li key={`${issue.chapter_id}-${issue.image_id || issue.url}`}>
                      「{issue.chapter_title || '未命名章节'}」
                      {issue.reason === 'missing'
                        ? '图片已删除'
                        : issue.reason === 'file_missing'
                          ? '图片文件缺失'
                          : '无权限访问'}
                    </li>
                  ))}
                  {imageIssues.length > 8 ? <li>…其余 {imageIssues.length - 8} 处</li> : null}
                </ul>
                <Checkbox
                  checked={allowImagePlaceholder}
                  onChange={(e) => onAllowImagePlaceholderChange(e.target.checked)}
                >
                  确认以占位符导出缺图（正式交稿前请补齐图片）
                </Checkbox>
              </div>
            }
          />
        ) : null}

        <ExportQcGate
          qcErrorCount={qcErrorCount}
          message={preflight?.checks?.find((c) => c.id === 'qc')?.message}
          acknowledged={acknowledgeQcErrors}
          onAcknowledgedChange={onAcknowledgeQcErrorsChange}
        />

        {blind && blindHits.length > 0 ? (
          <Alert
            className={styles.gateAlert}
            type="warning"
            showIcon
            message={`暗标提示：正文/目录仍可能含「${blindHits.slice(0, 5).join('、')}${blindHits.length > 5 ? '…' : ''}」，导出会尝试隐去企业称谓。`}
          />
        ) : null}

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
          {segment === 'body' ? (
            <>
              <div className={styles.fieldGrid}>
                <Form.Item label="中文字体">
                  <Select
                    value={options.font_cn ?? '宋体'}
                    disabled={blind}
                    options={FONT_OPTIONS}
                    onChange={(font_cn) => onPatchOptions({ font_cn })}
                  />
                </Form.Item>
                <Form.Item label="正文字号(pt)">
                  <Select
                    value={options.body_font_size_pt ?? 12}
                    disabled={blind}
                    options={[10.5, 12, 14, 16].map((v) => ({ value: v, label: String(v) }))}
                    onChange={(body_font_size_pt) => onPatchOptions({ body_font_size_pt })}
                  />
                </Form.Item>
                <Form.Item label="行距">
                  <Select
                    value={options.line_height ?? 1.25}
                    options={[
                      { value: 1.25, label: '1.25 倍' },
                      { value: 1.5, label: '1.5 倍' },
                      { value: 1.0, label: '单倍' },
                      { value: 2.0, label: '2 倍' },
                    ]}
                    onChange={(line_height) => onPatchOptions({ line_height })}
                  />
                </Form.Item>
              </div>
              <Typography.Text type="secondary" className={styles.subLabel}>
                标题 H1–H3（字号 pt · 对齐；字体默认同正文）
              </Typography.Text>
              <div className={styles.headingBlock}>
                <HeadingRow label="H1" value={hs?.h1} blind={blind} onChange={(n) => patchHeading('h1', n)} />
                <HeadingRow label="H2" value={hs?.h2} blind={blind} onChange={(n) => patchHeading('h2', n)} />
                <HeadingRow label="H3" value={hs?.h3} blind={blind} onChange={(n) => patchHeading('h3', n)} />
              </div>
            </>
          ) : null}

          {segment === 'toc' ? (
            <>
              <Form.Item
                label="目录"
                extra={options.split_by_l1 === true ? '本册可见目录不含页码' : 'Word 目录需在交稿前更新域'}
              >
                <Select
                  value={options.toc_mode ?? (options.include_static_toc === false ? 'none' : 'word_field')}
                  options={[
                    { value: 'none', label: '不生成目录' },
                    { value: 'visible_outline', label: '可见目录（无页码）' },
                    { value: 'word_field', label: 'Word 自动目录' },
                  ]}
                  onChange={(toc_mode) => onPatchOptions({ toc_mode, include_static_toc: toc_mode === 'word_field' })}
                />
              </Form.Item>
              <Form.Item label="评分响应索引">
                <Switch
                  checked={options.include_score_index !== false}
                  disabled={options.split_by_l1 === true}
                  onChange={(include_score_index) => onPatchOptions({ include_score_index })}
                />
              </Form.Item>
              <div className={styles.fieldGrid}>
                <Form.Item label="显示级别">
                  <Select
                    disabled={(options.toc_mode ?? (options.include_static_toc === false ? 'none' : 'word_field')) === 'none'}
                    value={options.toc_max_level ?? 3}
                    options={[1, 2, 3].map((v) => ({ value: v, label: `到第 ${v} 级` }))}
                    onChange={(toc_max_level) => onPatchOptions({ toc_max_level })}
                  />
                </Form.Item>
                <Form.Item label="前导符">
                  <Select
                    disabled={(options.toc_mode ?? (options.include_static_toc === false ? 'none' : 'word_field')) === 'none'}
                    value={options.toc_leader ?? 'dots'}
                    options={[
                      { value: 'dots', label: '……' },
                      { value: 'none', label: '无' },
                      { value: 'dash', label: '----' },
                    ]}
                    onChange={(toc_leader) => onPatchOptions({ toc_leader })}
                  />
                </Form.Item>
              </div>
            </>
          ) : null}

          {segment === 'page' ? (
            <>
              <div className={styles.fieldGrid}>
                <Form.Item label="纸型">
                  <Select
                    value={options.paper_size ?? 'a4'}
                    options={[
                      { value: 'a4', label: 'A4' },
                      { value: 'letter', label: 'Letter' },
                    ]}
                    onChange={(paper_size) => onPatchOptions({ paper_size })}
                  />
                </Form.Item>
                <Form.Item label="按章分节">
                  <Switch
                    checked={options.chapter_section_break !== false}
                    disabled={blind || options.split_by_l1 === true}
                    onChange={(chapter_section_break) => onPatchOptions({ chapter_section_break })}
                  />
                </Form.Item>
                <Form.Item
                  label="按一级章分册"
                  extra="每个一级章单独一本 DOCX；默认附本册可见目录，关闭评分索引"
                >
                  <Switch
                    checked={options.split_by_l1 === true}
                    onChange={(split_by_l1) =>
                      onPatchOptions(
                        split_by_l1
                          ? {
                              split_by_l1: true,
                              toc_mode: 'visible_outline',
                              include_static_toc: false,
                              include_score_index: false,
                              chapter_section_break: false,
                            }
                          : { split_by_l1: false },
                      )
                    }
                  />
                </Form.Item>
                <Form.Item label="页眉距边(mm)">
                  <InputNumber
                    min={10}
                    max={40}
                    style={{ width: '100%' }}
                    value={options.header_distance_mm ?? 20}
                    onChange={(v) => onPatchOptions({ header_distance_mm: Number(v) || 20 })}
                  />
                </Form.Item>
                <Form.Item label="页脚距边(mm)">
                  <InputNumber
                    min={10}
                    max={40}
                    style={{ width: '100%' }}
                    value={options.footer_distance_mm ?? 20}
                    onChange={(v) => onPatchOptions({ footer_distance_mm: Number(v) || 20 })}
                  />
                </Form.Item>
                <Form.Item label="上边距(mm)">
                  <InputNumber
                    min={10}
                    max={40}
                    style={{ width: '100%' }}
                    value={options.margin_top_mm ?? options.margin_mm ?? 25}
                    onChange={(v) => patchMarginSide('margin_top_mm', Number(v) || 25)}
                  />
                </Form.Item>
                <Form.Item label="下边距(mm)">
                  <InputNumber
                    min={10}
                    max={40}
                    style={{ width: '100%' }}
                    value={options.margin_bottom_mm ?? options.margin_mm ?? 25}
                    onChange={(v) => patchMarginSide('margin_bottom_mm', Number(v) || 25)}
                  />
                </Form.Item>
                <Form.Item label="左边距(mm)">
                  <InputNumber
                    min={10}
                    max={40}
                    style={{ width: '100%' }}
                    value={options.margin_left_mm ?? options.margin_mm ?? 25}
                    onChange={(v) => patchMarginSide('margin_left_mm', Number(v) || 25)}
                  />
                </Form.Item>
                <Form.Item label="右边距(mm)">
                  <InputNumber
                    min={10}
                    max={40}
                    style={{ width: '100%' }}
                    value={options.margin_right_mm ?? options.margin_mm ?? 25}
                    onChange={(v) => patchMarginSide('margin_right_mm', Number(v) || 25)}
                  />
                </Form.Item>
              </div>
              <Form.Item label="页眉文案">
                <Input
                  placeholder={blind ? '暗标模式已禁用页眉' : '可选；按章分节时优先用章标题'}
                  disabled={blind}
                  value={options.header_text ?? ''}
                  onChange={(e) => onPatchOptions({ header_text: e.target.value || null })}
                />
              </Form.Item>
              <Form.Item
                label="正文背景图 ID"
                extra={blind ? '暗标模式会移除正文背景图' : '填写图片库中的图片 ID；仅覆盖正文页，不覆盖封面和目录。'}
              >
                <Input
                  disabled={blind}
                  value={options.header_background_key ?? ''}
                  placeholder="可选"
                  onChange={(e) => onPatchOptions({ header_background_key: e.target.value.trim() || null })}
                />
              </Form.Item>
              <div className={styles.fieldGrid}>
                <Form.Item label="页码">
                  <Switch
                    checked={options.page_numbers !== false}
                    onChange={(page_numbers) => onPatchOptions({ page_numbers })}
                  />
                </Form.Item>
                <Form.Item label="页码对齐">
                  <Select
                    disabled={options.page_numbers === false}
                    value={options.page_number_align ?? 'center'}
                    options={[
                      { value: 'left', label: '左' },
                      { value: 'center', label: '中' },
                      { value: 'right', label: '右' },
                    ]}
                    onChange={(page_number_align) => onPatchOptions({ page_number_align })}
                  />
                </Form.Item>
                <Form.Item label="页码格式">
                  <Select
                    disabled={options.page_numbers === false}
                    value={options.page_number_format ?? 'numeric'}
                    options={[
                      { value: 'numeric', label: '1, 2, 3' },
                      { value: 'cn_page', label: '第1页' },
                    ]}
                    onChange={(page_number_format) => onPatchOptions({ page_number_format })}
                  />
                </Form.Item>
              </div>
            </>
          ) : null}

          {segment === 'table' ? (
            <div className={styles.fieldGrid}>
              <Form.Item label="外框线宽(pt)">
                <InputNumber
                  min={0.25}
                  max={3}
                  step={0.25}
                  style={{ width: '100%' }}
                  value={ts?.outer_border_pt ?? 0.5}
                  onChange={(v) =>
                    onPatchOptions({ table_style: { outer_border_pt: Number(v) || 0.5 } })
                  }
                />
              </Form.Item>
              <Form.Item label="内框线宽(pt)">
                <InputNumber
                  min={0.25}
                  max={3}
                  step={0.25}
                  style={{ width: '100%' }}
                  value={ts?.inner_border_pt ?? 0.5}
                  onChange={(v) =>
                    onPatchOptions({ table_style: { inner_border_pt: Number(v) || 0.5 } })
                  }
                />
              </Form.Item>
              <Form.Item label="表头底色">
                <Input
                  placeholder={blind ? '暗标禁用彩色' : '如 D9E2F3'}
                  disabled={blind}
                  value={ts?.header_fill ?? ''}
                  onChange={(e) =>
                    onPatchOptions({
                      table_style: { header_fill: e.target.value.trim() || null },
                    })
                  }
                />
              </Form.Item>
              <Form.Item label="奇数行底色">
                <Input
                  placeholder={blind ? '暗标禁用彩色' : '可选 hex'}
                  disabled={blind}
                  value={ts?.odd_row_fill ?? ''}
                  onChange={(e) =>
                    onPatchOptions({
                      table_style: { odd_row_fill: e.target.value.trim() || null },
                    })
                  }
                />
              </Form.Item>
              <Form.Item label="偶数行底色">
                <Input
                  placeholder={blind ? '暗标禁用彩色' : '可选 hex'}
                  disabled={blind}
                  value={ts?.even_row_fill ?? ''}
                  onChange={(e) =>
                    onPatchOptions({
                      table_style: { even_row_fill: e.target.value.trim() || null },
                    })
                  }
                />
              </Form.Item>
            </div>
          ) : null}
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
