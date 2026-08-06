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
import { useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { EmptyGuide } from '../../components/EmptyGuide';
import { StageTag } from '../../components/StatusTag';
import {
  STAGE_ROUTE,
  mockBids,
  type BidProject,
  type BidStage,
  type BizType,
} from '../../data/mock';

const { RangePicker } = DatePicker;

export function BidsPage() {
  const navigate = useNavigate();
  const [list, setList] = useState(mockBids);
  const [keyword, setKeyword] = useState('');
  const [bizType, setBizType] = useState<BizType | '全部'>('全部');
  const [stage, setStage] = useState<BidStage | '全部'>('全部');
  const [range, setRange] = useState<[dayjs.Dayjs, dayjs.Dayjs] | null>(null);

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
          <Popconfirm
            title="删除后不可恢复"
            onConfirm={() => {
              setList((prev) => prev.filter((i) => i.id !== row.id));
              message.success('已删除');
            }}
          >
            <Button type="link" danger style={{ padding: 0 }}>
              删除
            </Button>
          </Popconfirm>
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
        <Button type="primary" onClick={() => navigate('/bids/new')}>
          新建标书
        </Button>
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
        {filtered.length === 0 ? (
          <EmptyGuide
            description="暂无标书"
            primaryText="新建标书"
            onPrimary={() => navigate('/bids/new')}
          />
        ) : (
          <Table
            rowKey="id"
            columns={columns}
            dataSource={filtered}
            pagination={{ pageSize: 10, showSizeChanger: false }}
          />
        )}
      </div>
    </div>
  );
}
