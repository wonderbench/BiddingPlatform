import { Button, Progress, Space, Table, Typography } from 'antd';
import dayjs from 'dayjs';
import relativeTime from 'dayjs/plugin/relativeTime';
import 'dayjs/locale/zh-cn';
import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { EmptyGuide } from '../../components/EmptyGuide';
import { StageTag } from '../../components/StatusTag';
import {
  STAGE_ROUTE,
  currentUser,
  mockBids,
  type BidProject,
} from '../../data/mock';

dayjs.extend(relativeTime);
dayjs.locale('zh-cn');

function formatNow() {
  return dayjs().format('YYYY年M月D日 dddd HH:mm');
}

export function HomePage() {
  const navigate = useNavigate();
  const [nowText, setNowText] = useState(formatNow);

  useEffect(() => {
    const tick = () => setNowText(formatNow());
    const id = window.setInterval(tick, 30_000);
    return () => window.clearInterval(id);
  }, []);

  const total = mockBids.length;
  const processing = mockBids.filter((b) => b.stage !== 'export').length;
  const completed = mockBids.filter((b) => b.stage === 'export').length;
  const recent = mockBids.slice(0, 8);

  const stats = [
    { key: 'total', label: '总投标任务', value: total, tone: 'is-primary', delta: 2 },
    { key: 'processing', label: '当前处理项目', value: processing, tone: 'is-warning', delta: -1 },
    { key: 'completed', label: '已完成项目', value: completed, tone: 'is-success', delta: 1 },
  ];

  const columns = [
    {
      title: '项目名称',
      dataIndex: 'title',
      render: (text: string, row: BidProject) => (
        <Button
          type="link"
          style={{ padding: 0, height: 'auto' }}
          onClick={() => navigate(`/bids/${row.id}/${STAGE_ROUTE[row.stage]}`)}
        >
          {text}
        </Button>
      ),
    },
    { title: '类型', dataIndex: 'bizType', width: 90 },
    {
      title: '阶段',
      dataIndex: 'stage',
      width: 90,
      render: (s: BidProject['stage']) => <StageTag stage={s} />,
    },
    {
      title: '进度',
      dataIndex: 'progress',
      width: 160,
      render: (p: number) => <Progress percent={p} size="small" />,
    },
    {
      title: '更新',
      dataIndex: 'updatedAt',
      width: 120,
      render: (t: string) => dayjs(t).fromNow(),
    },
    {
      title: '操作',
      width: 160,
      render: (_: unknown, row: BidProject) => (
        <Space>
          <Button
            type="link"
            style={{ padding: 0 }}
            onClick={() => navigate(`/bids/${row.id}/${STAGE_ROUTE[row.stage]}`)}
          >
            继续编辑
          </Button>
          {row.stage === 'export' || row.chapterDone > 0 ? (
            <Button
              type="link"
              style={{ padding: 0 }}
              onClick={() => navigate(`/bids/${row.id}/export`)}
            >
              导出
            </Button>
          ) : null}
        </Space>
      ),
    },
  ];

  return (
    <div className="page">
      <div className="page-greeting">
        <Typography.Title level={4} style={{ margin: 0 }}>
          你好，{currentUser.nickname}
        </Typography.Title>
        <div className="page-greeting-time">{nowText}</div>
      </div>

      <div className="stat-row">
        {stats.map((item) => {
          const up = item.delta > 0;
          const flat = item.delta === 0;
          return (
            <div key={item.key} className="stat-card">
              <div className="stat-main">
                <div className="stat-label">{item.label}</div>
                <div className={`stat-value ${item.tone}`}>{item.value}</div>
              </div>
              <div className={`stat-delta ${flat ? 'is-flat' : up ? 'is-up' : 'is-down'}`}>
                <div className="stat-delta-label">
                  {flat ? '较上周持平' : up ? '较上周增加' : '较上周减少'}
                </div>
                <div className="stat-delta-value">
                  {flat ? '0' : `${up ? '+' : ''}${item.delta}`}
                </div>
              </div>
            </div>
          );
        })}
      </div>

      <div className="card section-block">
        <div className="section-header">
          <div className="section-title">最近项目</div>
          <button type="button" className="section-more" onClick={() => navigate('/bids')}>
            全部标书 →
          </button>
        </div>
        {recent.length === 0 ? (
          <EmptyGuide
            description="暂无标书"
            primaryText="新建标书"
            onPrimary={() => navigate('/bids/new')}
            secondaryText="先配置模型"
            onSecondary={() => navigate('/settings/ai')}
          />
        ) : (
          <Table
            rowKey="id"
            columns={columns}
            dataSource={recent}
            pagination={false}
            size="middle"
          />
        )}
      </div>
    </div>
  );
}
