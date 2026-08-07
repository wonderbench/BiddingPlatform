import {
  ArrowLeftOutlined,
  MoreOutlined,
} from '@ant-design/icons';
import { Button, Dropdown, Input, Modal, Space, Typography, message } from 'antd';
import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ApiError, deleteProject, fetchProject, updateProject } from '../api/client';
import { StepHeader } from './StepHeader';
import type { BidStage } from '../data/mock';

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
  const [title, setTitle] = useState('未命名标书');
  const [editing, setEditing] = useState(false);
  const [loadingTitle, setLoadingTitle] = useState(true);

  useEffect(() => {
    let cancelled = false;
    setLoadingTitle(true);
    fetchProject(bidId)
      .then((project) => {
        if (!cancelled) {
          setTitle(project.title || '未命名标书');
        }
      })
      .catch(() => {
        if (!cancelled) {
          setTitle('未命名标书');
        }
      })
      .finally(() => {
        if (!cancelled) {
          setLoadingTitle(false);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [bidId]);

  const saveTitle = async (nextTitle: string) => {
    const trimmed = nextTitle.trim() || '未命名标书';
    setTitle(trimmed);
    try {
      await updateProject(bidId, { title: trimmed });
      message.success('已保存');
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '保存失败';
      message.error(msg);
    }
  };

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
                void saveTitle(title);
              }}
              onPressEnter={() => {
                setEditing(false);
                void saveTitle(title);
              }}
              style={{ width: 360 }}
            />
          ) : (
            <Typography.Title
              level={5}
              style={{ margin: 0, cursor: loadingTitle ? 'default' : 'pointer' }}
              onClick={() => !loadingTitle && setEditing(true)}
            >
              {loadingTitle ? '加载中…' : title}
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
                    Modal.confirm({
                      title: '确认删除该项目？',
                      content: '删除后不可恢复。',
                      okText: '删除',
                      okType: 'danger',
                      cancelText: '取消',
                      onOk: async () => {
                        try {
                          await deleteProject(bidId);
                          message.success('已删除');
                          navigate('/bids');
                        } catch (err) {
                          const msg = err instanceof ApiError ? err.message : '删除失败';
                          message.error(msg);
                          throw err;
                        }
                      },
                    });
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
