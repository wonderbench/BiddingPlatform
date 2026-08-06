import { Button, Progress, Space, Table, Typography } from 'antd';
import dayjs from 'dayjs';
import relativeTime from 'dayjs/plugin/relativeTime';
import 'dayjs/locale/zh-cn';
import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  ApiError,
  fetchMe,
  listProjects,
  type ProjectPublic,
  type UserPublic,
} from '../../api/client';
import { EmptyGuide } from '../../components/EmptyGuide';
import { StageTag } from '../../components/StatusTag';
import { STAGE_ROUTE, type BidStage } from '../../data/mock';

dayjs.extend(relativeTime);
dayjs.locale('zh-cn');

function formatNow() {
  return dayjs().format('YYYY年M月D日 dddd HH:mm');
}

function mapStep(step: string): BidStage {
  if (step === 'draft') return 'extract';
  if (
    step === 'extract' ||
    step === 'plan' ||
    step === 'outline' ||
    step === 'write' ||
    step === 'export'
  ) {
    return step;
  }
  return 'extract';
}

type HomeRow = {
  id: string;
  title: string;
  bizType: string;
  stage: BidStage;
  progress: number;
  updatedAt: string;
};

function toHomeRow(p: ProjectPublic): HomeRow {
  const stage = mapStep(p.current_step);
  const progressMap: Record<BidStage, number> = {
    extract: 15,
    plan: 35,
    outline: 55,
    write: 75,
    export: 100,
  };
  return {
    id: p.id,
    title: p.title,
    bizType: p.biz_type || '其他',
    stage,
    progress: progressMap[stage],
    updatedAt: p.updated_at,
  };
}

export function HomePage() {
  const navigate = useNavigate();
  const [nowText, setNowText] = useState(formatNow);
  const [user, setUser] = useState<UserPublic | null>(null);
  const [projects, setProjects] = useState<HomeRow[]>([]);
  const [loadError, setLoadError] = useState<string | null>(null);

  useEffect(() => {
    const tick = () => setNowText(formatNow());
    const id = window.setInterval(tick, 30_000);
    return () => window.clearInterval(id);
  }, []);

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      try {
        const [me, items] = await Promise.all([fetchMe(), listProjects()]);
        if (cancelled) return;
        setUser(me);
        setProjects(items.map(toHomeRow));
        setLoadError(null);
      } catch (err) {
        if (!cancelled) {
          setLoadError(err instanceof ApiError ? err.message : '加载失败');
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  const total = projects.length;
  const processing = projects.filter((b) => b.stage !== 'export').length;
  const completed = projects.filter((b) => b.stage === 'export').length;
  const recent = projects.slice(0, 8);
  const nickname = user?.nickname || '用户';

  const stats = [
    { key: 'total', label: '总投标任务', value: total, tone: 'is-primary' },
    { key: 'processing', label: '当前处理项目', value: processing, tone: 'is-warning' },
    { key: 'completed', label: '已完成项目', value: completed, tone: 'is-success' },
  ];

  const columns = [
    {
      title: '项目名称',
      dataIndex: 'title',
      render: (text: string, row: HomeRow) => (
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
      render: (s: BidStage) => <StageTag stage={s} />,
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
      render: (_: unknown, row: HomeRow) => (
        <Space>
          <Button
            type="link"
            style={{ padding: 0 }}
            onClick={() => navigate(`/bids/${row.id}/${STAGE_ROUTE[row.stage]}`)}
          >
            继续编辑
          </Button>
          {row.stage === 'export' || row.stage === 'write' ? (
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
          你好，{nickname}
        </Typography.Title>
        <div className="page-greeting-time">{nowText}</div>
      </div>

      {loadError ? (
        <div style={{ marginBottom: 12, color: 'var(--color-danger)', fontSize: 13 }}>
          {loadError}
        </div>
      ) : null}

      <div className="stat-row">
        {stats.map((item) => (
          <div key={item.key} className="stat-card">
            <div className="stat-main">
              <div className="stat-label">{item.label}</div>
              <div className={`stat-value ${item.tone}`}>{item.value}</div>
            </div>
          </div>
        ))}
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
