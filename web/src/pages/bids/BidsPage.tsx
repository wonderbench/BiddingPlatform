import {
  Button,
  DatePicker,
  Input,
  Popconfirm,
  Select,
  Space,
  Table,
  Typography,
  message,
} from 'antd';
import dayjs from 'dayjs';
import { useEffect, useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ApiError, deleteProject, listProjects, type ProjectPublic } from '../../api/client';
import { useAuth } from '../../contexts/AuthContext';
import { EmptyGuide } from '../../components/EmptyGuide';
import { StageTag } from '../../components/StatusTag';
import { STAGE_ROUTE, type BidProject, type BidStage, type BizType } from '../../data/mock';

const { RangePicker } = DatePicker;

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

function mapBizType(biz: string): BizType {
  if (biz === '工程' || biz === '货物' || biz === '服务' || biz === '信息化' || biz === '其他') {
    return biz;
  }
  if (biz === 'IT信息') return '信息化';
  return '其他';
}

function toBidProject(p: ProjectPublic): BidProject {
  return {
    id: p.id,
    title: p.title,
    bizType: mapBizType(p.biz_type),
    stage: mapStep(p.current_step),
    progress: 0,
    chapterDone: 0,
    chapterTotal: 0,
    wordCount: 0,
    updatedAt: p.updated_at,
  };
}

export function BidsPage() {
  const navigate = useNavigate();
  const { user } = useAuth();
  const isAdmin = user?.role === 'admin';
  const canWrite = user?.role === 'admin' || user?.role === 'worker';
  const [list, setList] = useState<BidProject[]>([]);
  const [loading, setLoading] = useState(true);
  const [keyword, setKeyword] = useState('');
  const [bizType, setBizType] = useState<BizType | '全部'>('全部');
  const [stage, setStage] = useState<BidStage | '全部'>('全部');
  const [range, setRange] = useState<[dayjs.Dayjs, dayjs.Dayjs] | null>(null);

  const load = async () => {
    setLoading(true);
    try {
      const items = await listProjects();
      setList(items.map(toBidProject));
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '加载标书失败';
      message.error(msg);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const filtered = useMemo(() => {
    return list.filter((item) => {
      if (keyword && !item.title.includes(keyword)) return false;
      if (bizType !== '全部' && item.bizType !== bizType) return false;
      if (stage !== '全部' && item.stage !== stage) return false;
      if (range) {
        const t = dayjs(item.updatedAt);
        if (t.isBefore(range[0], 'day') || t.isAfter(range[1], 'day')) return false;
      }
      return true;
    });
  }, [list, keyword, bizType, stage, range]);

  const columns = [
    { title: '名称', dataIndex: 'title', ellipsis: true },
    { title: '类型', dataIndex: 'bizType', width: 90 },
    {
      title: '阶段',
      dataIndex: 'stage',
      width: 90,
      render: (s: BidStage) => <StageTag stage={s} />,
    },
    {
      title: '章节进度',
      width: 110,
      render: (_: unknown, row: BidProject) =>
        row.chapterTotal ? `${row.chapterDone}/${row.chapterTotal}` : '—',
    },
    {
      title: '字数',
      dataIndex: 'wordCount',
      width: 100,
      render: (n: number) => (n ? n.toLocaleString() : '—'),
    },
    {
      title: '更新时间',
      dataIndex: 'updatedAt',
      width: 160,
      render: (t: string) => dayjs(t).format('YYYY-MM-DD HH:mm'),
    },
    {
      title: '操作',
      width: 220,
      render: (_: unknown, row: BidProject) => (
        <Space>
          {canWrite ? (
            <>
              <Button
                type="link"
                style={{ padding: 0 }}
                onClick={() => navigate(`/bids/${row.id}/${STAGE_ROUTE[row.stage]}`)}
              >
                继续
              </Button>
              <Button
                type="link"
                style={{ padding: 0 }}
                onClick={() => navigate(`/bids/${row.id}/export`)}
              >
                导出
              </Button>
            </>
          ) : null}
          {isAdmin ? (
            <Popconfirm
              title="删除后不可恢复"
              onConfirm={async () => {
                try {
                  await deleteProject(row.id);
                  setList((prev) => prev.filter((i) => i.id !== row.id));
                  message.success('已删除');
                } catch (err) {
                  const msg = err instanceof ApiError ? err.message : '删除失败';
                  message.error(msg);
                }
              }}
            >
              <Button type="link" danger style={{ padding: 0 }}>
                删除
              </Button>
            </Popconfirm>
          ) : null}
        </Space>
      ),
    },
  ];

  return (
    <div className="page">
      <div className="page-toolbar">
        <Typography.Title level={4} style={{ margin: 0 }}>
          我的标书
        </Typography.Title>
        {canWrite ? (
          <Button type="primary" onClick={() => navigate('/bids/new')}>
            新建标书
          </Button>
        ) : null}
      </div>

      <div className="card filter-bar">
        <Space wrap size={12}>
          <Input.Search
            placeholder="道路综合养护"
            allowClear
            style={{ width: 220 }}
            onSearch={setKeyword}
            onChange={(e) => !e.target.value && setKeyword('')}
          />
          <Select
            style={{ width: 140 }}
            value={bizType}
            onChange={setBizType}
            options={['全部', '工程', '货物', '服务', '信息化', '其他'].map((v) => ({
              value: v,
              label: v === '全部' ? '全部类型' : v,
            }))}
          />
          <Select
            style={{ width: 140 }}
            value={stage}
            onChange={setStage}
            options={[
              { value: '全部', label: '全部阶段' },
              { value: 'extract', label: '提取中' },
              { value: 'plan', label: '规划' },
              { value: 'outline', label: '目录' },
              { value: 'write', label: '写作中' },
              { value: 'export', label: '已导出' },
            ]}
          />
          <RangePicker
            onChange={(vals) =>
              setRange(vals && vals[0] && vals[1] ? [vals[0], vals[1]] : null)
            }
          />
        </Space>
      </div>

      <div className="card">
        {!loading && filtered.length === 0 ? (
          <EmptyGuide
            description="暂无标书"
            primaryText={canWrite ? '新建标书' : undefined}
            onPrimary={canWrite ? () => navigate('/bids/new') : undefined}
          />
        ) : (
          <Table
            rowKey="id"
            loading={loading}
            columns={columns}
            dataSource={filtered}
            pagination={{ pageSize: 10, showSizeChanger: false }}
          />
        )}
      </div>
    </div>
  );
}
