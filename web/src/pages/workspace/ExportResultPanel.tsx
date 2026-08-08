import { Alert, Button, Table, Typography } from 'antd';
import type { ExportOptions, ExportPreflightPublic, ExportProfile, ExportPublic } from '../../api/client';
import { profileLabel, tocLeaderLabel } from './exportPresets';
import styles from './ExportPage.module.css';

type Props = {
  projectTitle: string;
  options: ExportOptions;
  profile: ExportProfile;
  history: ExportPublic[];
  preflight: ExportPreflightPublic | null;
  onDownload: (row: ExportPublic) => void;
};

function marginSummary(options: ExportOptions): string {
  const t = options.margin_top_mm ?? options.margin_mm ?? 25;
  const b = options.margin_bottom_mm ?? options.margin_mm ?? 25;
  const l = options.margin_left_mm ?? options.margin_mm ?? 25;
  const r = options.margin_right_mm ?? options.margin_mm ?? 25;
  if (t === b && b === l && l === r) return `${t}mm`;
  return `上${t}/下${b}/左${l}/右${r}mm`;
}

function pageNumberSummary(options: ExportOptions): string {
  if (options.page_numbers === false) return '无页码';
  const align =
    options.page_number_align === 'left'
      ? '左'
      : options.page_number_align === 'right'
        ? '右'
        : '中';
  const fmt = options.page_number_format === 'cn_page' ? '第N页' : '1,2,3';
  return `${fmt}·${align}`;
}

export function ExportResultPanel({
  projectTitle,
  options,
  profile,
  history,
  preflight,
  onDownload,
}: Props) {
  const coverTitle = profile === 'blind' ? '投标文件' : projectTitle || '项目标题';
  const tocPart =
    options.include_static_toc === false
      ? '无目录'
      : `目录 L${options.toc_max_level ?? 3}·${tocLeaderLabel(options.toc_leader)}`;

  return (
    <div className={`card panel ${styles.resultPanel}`}>
      <div className="section-title" style={{ marginBottom: 12 }}>
        出稿摘要
      </div>

      <div className={styles.summaryStrip}>
        <span>
          <Typography.Text type="secondary">封面</Typography.Text> {coverTitle}
        </span>
        <span>
          <Typography.Text type="secondary">预设</Typography.Text> {profileLabel(profile)}
        </span>
        <span>
          <Typography.Text type="secondary">正文</Typography.Text>{' '}
          {options.font_cn ?? '宋体'}/{options.body_font_size_pt ?? 12}pt
        </span>
        <span>
          <Typography.Text type="secondary">目录</Typography.Text> {tocPart}
        </span>
        <span>
          <Typography.Text type="secondary">边距</Typography.Text> {marginSummary(options)}
        </span>
        <span>
          <Typography.Text type="secondary">页码</Typography.Text> {pageNumberSummary(options)}
        </span>
      </div>

      {preflight && !preflight.can_export ? (
        <Alert
          style={{ marginBottom: 12 }}
          type="warning"
          showIcon
          message="暂不可导出，请先完成目录与正文"
        />
      ) : null}

      <div className="section-title" style={{ marginBottom: 8 }}>
        导出历史
      </div>
      <div className={styles.historyWrap}>
        <Table
          size="small"
          pagination={false}
          rowKey="id"
          locale={{ emptyText: '尚无导出记录' }}
          dataSource={history}
          columns={[
            {
              title: '时间',
              dataIndex: 'created_at',
              width: 170,
              render: (v: string) =>
                new Date(v).toLocaleString('zh-CN', { hour12: false }),
            },
            {
              title: '预设',
              width: 100,
              render: (_: unknown, row: ExportPublic) =>
                profileLabel(row.profile, row.blind_mode),
            },
            {
              title: '状态',
              dataIndex: 'status',
              width: 90,
            },
            {
              title: '操作',
              width: 80,
              render: (_: unknown, row: ExportPublic) =>
                row.download_ready ? (
                  <Button type="link" style={{ padding: 0 }} onClick={() => void onDownload(row)}>
                    下载
                  </Button>
                ) : (
                  '—'
                ),
            },
          ]}
        />
      </div>
    </div>
  );
}
