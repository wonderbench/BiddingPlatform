import type { ExportOptions, ExportProfile } from '../../api/client';
import type { HeadingStylesOptions } from '../../api/generated/models/headingStylesOptions';
import type { TableStyleOptions } from '../../api/generated/models/tableStyleOptions';

/** 正式标书默认：章黑体4号居中；节/条黑体小4居左 */
const DEFAULT_HEADING_STYLES: HeadingStylesOptions = {
  h1: { font_cn: '黑体', size_pt: 14, align: 'center' },
  h2: { font_cn: '黑体', size_pt: 12, align: 'left' },
  h3: { font_cn: '黑体', size_pt: 12, align: 'left' },
};

/** 自定义配置：节三号居中 / 条四号居左 / 三级小四 */
const CUSTOM_HEADING_STYLES: HeadingStylesOptions = {
  h1: { font_cn: '宋体', size_pt: 16, align: 'center' },
  h2: { font_cn: '宋体', size_pt: 14, align: 'left' },
  h3: { font_cn: '宋体', size_pt: 12, align: 'left' },
};

const NEUTRAL_TABLE_STYLE: TableStyleOptions = {
  outer_border_pt: 0.5,
  inner_border_pt: 0.5,
  header_fill: null,
  odd_row_fill: null,
  even_row_fill: null,
};

const TABLE_PROFILE_STYLE: TableStyleOptions = {
  outer_border_pt: 0.75,
  inner_border_pt: 0.5,
  header_fill: 'D9E2F3',
  odd_row_fill: null,
  even_row_fill: null,
};

const CUSTOM_TABLE_STYLE: TableStyleOptions = {
  outer_border_pt: 0.5,
  inner_border_pt: 0.5,
  header_fill: '91ACE0',
  odd_row_fill: 'EDF1FA',
  even_row_fill: 'FFFFFF',
};

function baseOptions(
  profile: ExportProfile,
  extras: Partial<ExportOptions> = {},
): ExportOptions {
  return {
    profile,
    paper_size: 'a4',
    font_cn: '宋体',
    font_en: 'Times New Roman',
    body_font_size_pt: 12,
    line_height: 1.25,
    margin_mm: 25,
    margin_top_mm: 25,
    margin_bottom_mm: 25,
    margin_left_mm: 25,
    margin_right_mm: 25,
    header_distance_mm: 20,
    footer_distance_mm: 20,
    page_numbers: true,
    page_number_align: 'center',
    page_number_format: 'numeric',
    include_static_toc: true,
    toc_mode: 'word_field',
    toc_max_level: 3,
    toc_leader: 'dots',
    header_text: null,
    heading_styles: { ...DEFAULT_HEADING_STYLES },
    table_style: { ...NEUTRAL_TABLE_STYLE },
    include_score_index: true,
    chapter_section_break: true,
    cover_enabled: false,
    image_frame_enabled: false,
    header_background_key: null,
    blind_mode: false,
    split_by_l1: false,
    split_chapter_title: null,
    ...extras,
  };
}

export const PROFILE_META: Record<
  ExportProfile,
  { title: string; desc: string; defaults: ExportOptions }
> = {
  normal: {
    title: '普通明标',
    desc: 'A4 正式版式、自动目录与按章分节',
    defaults: baseOptions('normal'),
  },
  table: {
    title: '表格强化',
    desc: '表头浅底、略收紧正文字号',
    defaults: baseOptions('table', {
      body_font_size_pt: 10.5,
      table_style: { ...TABLE_PROFILE_STYLE },
    }),
  },
  // wire 值仍为 blind；产品文案改为「自定义配置」
  blind: {
    title: '自定义配置',
    desc: '异边距参考版式、按一级章分册、宋体标题与表格配色',
    defaults: baseOptions('blind', {
      blind_mode: false,
      line_height: 1.5,
      margin_mm: null,
      margin_top_mm: 25.4,
      margin_bottom_mm: 25.4,
      margin_left_mm: 31.75,
      margin_right_mm: 31.75,
      split_by_l1: true,
      include_static_toc: false,
      toc_mode: 'visible_outline',
      include_score_index: false,
      chapter_section_break: false,
      heading_styles: { ...CUSTOM_HEADING_STYLES },
      table_style: { ...CUSTOM_TABLE_STYLE },
    }),
  },
};

export function profileLabel(profile?: string | null, blind?: boolean): string {
  if (profile === 'blind' || blind) return '自定义配置';
  if (profile === 'table') return '表格强化';
  return '普通明标';
}

/** 四边距变更时同步兼容字段 margin_mm（四边相等时写入，否则置空） */
export function patchMargins(
  prev: ExportOptions,
  sides: Partial<
    Pick<
      ExportOptions,
      'margin_top_mm' | 'margin_bottom_mm' | 'margin_left_mm' | 'margin_right_mm'
    >
  >,
): Partial<ExportOptions> {
  const top = sides.margin_top_mm ?? prev.margin_top_mm ?? 25;
  const bottom = sides.margin_bottom_mm ?? prev.margin_bottom_mm ?? 25;
  const left = sides.margin_left_mm ?? prev.margin_left_mm ?? 25;
  const right = sides.margin_right_mm ?? prev.margin_right_mm ?? 25;
  const equal = top === bottom && bottom === left && left === right;
  return {
    ...sides,
    margin_top_mm: top,
    margin_bottom_mm: bottom,
    margin_left_mm: left,
    margin_right_mm: right,
    margin_mm: equal ? top : null,
  };
}
