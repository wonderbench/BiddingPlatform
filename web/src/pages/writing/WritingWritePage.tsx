import { DownOutlined, ReloadOutlined, StopOutlined } from '@ant-design/icons';
import { Button, Dropdown, Input, Modal, Progress, Space, message } from 'antd';
import { useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { ChapterStatusDot } from '../../components/StatusTag';
import { WritingFooterBar, WritingShell } from '../../layouts/WritingShell';
import { mockChapters } from '../../data/mock';

export function WritingWritePage() {
  const { id = 'bid-001' } = useParams();
  const navigate = useNavigate();
  const [active, setActive] = useState(mockChapters[0].key);
  const [content, setContent] = useState(
    '针对本项目招标范围与技术要求，我司从总体目标、技术路线与实施保障三方面进行响应……',
  );
  const [writing, setWriting] = useState(false);
  const done = mockChapters.filter((c) => c.status === 'done' || c.status === 'editing').length;

  const startBatch = () => {
    Modal.confirm({
      title: '一键编写',
      content: '默认跳过已完成章节。确认开始？',
      onOk: () => {
        setWriting(true);
        message.success('已开始编写');
        setTimeout(() => setWriting(false), 2000);
      },
    });
  };

  return (
    <WritingShell
      step="write"
      bidId={id}
      reached="write"
      footer={
        <WritingFooterBar
          left={
            <Dropdown
              menu={{
                items: [
                  {
                    key: 'outline',
                    label: '生成方案目录',
                    onClick: () => navigate(`/bids/${id}/outline`),
                  },
                ],
              }}
            >
              <Button icon={<DownOutlined />}>回退</Button>
            </Dropdown>
          }
          center={
            <Space>
              {writing ? (
                <Button danger icon={<StopOutlined />} onClick={() => setWriting(false)}>
                  停止
                </Button>
              ) : (
                <Button type="primary" icon={<ReloadOutlined />} onClick={startBatch}>
                  一键编写
                </Button>
              )}
              <Button onClick={() => message.success('已保存')}>保存</Button>
              <Button type="primary" onClick={() => navigate(`/bids/${id}/export`)}>
                去导出
              </Button>
            </Space>
          }
        />
      }
    >
      <div className="writing-split has-aside write-layout">
        <aside className="wc-side-nav">
          <div className="wc-side-title">
            章节
            <Progress
              percent={Math.round((done / mockChapters.length) * 100)}
              size="small"
              style={{ width: 72, marginLeft: 8 }}
            />
          </div>
          {mockChapters.map((c) => (
            <button
              key={c.key}
              type="button"
              className={`chapter-item ${active === c.key ? 'is-active' : ''}`}
              onClick={() => setActive(c.key)}
            >
              <ChapterStatusDot status={c.status} />
              <span className="chapter-title">{c.title}</span>
            </button>
          ))}
        </aside>

        <div className="wc-doc-panel">
          <div className="wc-doc-head">
            <strong>{mockChapters.find((c) => c.key === active)?.title}</strong>
            <span className="meta">{content.length} 字</span>
          </div>
          <AlertNote writing={writing} />
          <Input.TextArea
            value={content}
            onChange={(e) => setContent(e.target.value)}
            className="wc-doc-editor"
            autoSize={{ minRows: 20 }}
          />
        </div>
      </div>
    </WritingShell>
  );
}

function AlertNote({ writing }: { writing: boolean }) {
  return (
    <div className="write-tips">
      {writing ? <span className="write-tip running">正在编写当前章节…</span> : null}
      <span className="write-tip">内容由 AI 生成，请人工审核</span>
    </div>
  );
}
