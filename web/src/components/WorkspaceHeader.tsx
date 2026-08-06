import {
  ArrowLeftOutlined,
  MoreOutlined,
} from '@ant-design/icons';
import { Button, Dropdown, Input, Space, Typography, message } from 'antd';
import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { StepHeader } from './StepHeader';
import type { BidStage } from '../data/mock';
import { mockBids } from '../data/mock';

interface WorkspaceHeaderProps {
  bidId: string;
  current: BidStage;
  reached?: BidStage;
  extra?: React.ReactNode;
}

export function WorkspaceHeader({
  bidId,
  current,
  reached = 'write',
  extra,
}: WorkspaceHeaderProps) {
  const navigate = useNavigate();
  const bid = mockBids.find((b) => b.id === bidId);
  const [title, setTitle] = useState(bid?.title ?? '未命名标书');
  const [editing, setEditing] = useState(false);

  return (
    <div className="workspace-header">
      <div className="workspace-header-top">
        <Space size={12}>
          <Button
            type="text"
            icon={<ArrowLeftOutlined />}
            onClick={() => navigate('/bids')}
          >
            返回列表
          </Button>
          {editing ? (
            <Input
              value={title}
              autoFocus
              onChange={(e) => setTitle(e.target.value)}
              onBlur={() => {
                setEditing(false);
                message.success('已保存');
              }}
              onPressEnter={() => {
                setEditing(false);
                message.success('已保存');
              }}
              style={{ width: 360 }}
            />
          ) : (
            <Typography.Title
              level={5}
              style={{ margin: 0, cursor: 'pointer' }}
              onClick={() => setEditing(true)}
            >
              {title}
            </Typography.Title>
          )}
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            已保存 · 刚刚
          </Typography.Text>
        </Space>
        <Space>
          {extra}
          <Dropdown
            menu={{
              items: [
                {
                  key: 'rename',
                  label: '重命名',
                  onClick: () => setEditing(true),
                },
                {
                  key: 'model',
                  label: '模型设置',
                  onClick: () => navigate('/settings/ai'),
                },
                { type: 'divider' },
                {
                  key: 'delete',
                  label: '删除项目',
                  danger: true,
                  onClick: () => {
                    message.success('已删除');
                    navigate('/bids');
                  },
                },
              ],
            }}
          >
            <Button type="text" icon={<MoreOutlined />} />
          </Dropdown>
        </Space>
      </div>
      <StepHeader bidId={bidId} current={current} reached={reached} />
    </div>
  );
}
