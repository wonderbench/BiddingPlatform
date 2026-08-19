import { Alert, Button, Table } from 'antd';
import type { ExportPreflightPublic, ExportPublic } from '../../api/client';
import { profileLabel } from './exportPresets';
import styles from './ExportPage.module.css';

type Props = {
  history: ExportPublic[];
  preflight: ExportPreflightPublic | null;
  onDownload: (row: ExportPublic) => void;
};

export function ExportResultPanel({ history, preflight, onDownload }: Props) {
  const imageBlocked = Boolean(preflight?.image_issues?.length);
  const emptyChaptersHint = preflight?.checks?.find(
    (c) => c.id === 'empty_chapters' && c.message.includes('无正文'),
  );
  return (
    <div className={`card panel ${styles.resultPanel}`}>
      {preflight && !preflight.can_export ? (
        <Alert
          style={{ marginBottom: 12 }}
          type="warning"
          showIcon
          message={
            imageBlocked
              ? '存在失效图片，默认不可导出；可在左侧确认后以占位符导出'
              : '暂不可导出，请先完成目录与正文'
          }
        />
      ) : null}

      {emptyChaptersHint ? (
        <Alert
          style={{ marginBottom: 12 }}
          type="warning"
          showIcon
          message={emptyChaptersHint.message}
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
              title: '文件',
              ellipsis: true,
              render: (_: unknown, row: ExportPublic) => {
                const chapter = row.options?.split_chapter_title?.trim();
                if (chapter) return chapter;
                if (row.options?.split_by_l1) return '分册';
                return '全文';
              },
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
