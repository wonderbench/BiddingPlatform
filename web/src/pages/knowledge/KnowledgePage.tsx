import { Button, Space, Table, Upload, message } from 'antd';
import dayjs from 'dayjs';
import { useState } from 'react';
import { EmptyGuide } from '../../components/EmptyGuide';
import { KnowledgeStatusTag } from '../../components/StatusTag';
import { mockKnowledge, type KnowledgeItem } from '../../data/mock';

export function KnowledgePage() {
  const [list, setList] = useState(mockKnowledge);

  const columns = [
    { title: '名称', dataIndex: 'name', ellipsis: true },
    { title: '类型', dataIndex: 'type', width: 80 },
    { title: '大小', dataIndex: 'size', width: 100 },
    {
      title: '状态',
      dataIndex: 'status',
      width: 100,
      render: (s: KnowledgeItem['status']) => <KnowledgeStatusTag status={s} />,
    },
    {
      title: '更新时间',
      dataIndex: 'updatedAt',
      width: 160,
      render: (t: string) => dayjs(t).format('YYYY-MM-DD HH:mm'),
    },
    {
      title: '操作',
      width: 200,
      render: (_: unknown, row: KnowledgeItem) => (
        <Space>
          <Button type="link" style={{ padding: 0 }} disabled={row.status !== 'ready'}>
            预览
          </Button>
          {row.status === 'failed' ? (
            <Button
              type="link"
              style={{ padding: 0 }}
              onClick={() => {
                setList((prev) =>
                  prev.map((i) => (i.id === row.id ? { ...i, status: 'parsing' } : i)),
                );
                message.success('已重新解析');
              }}
            >
              重解析
            </Button>
          ) : null}
          <Button
            type="link"
            danger
            style={{ padding: 0 }}
            onClick={() => {
              setList((prev) => prev.filter((i) => i.id !== row.id));
              message.success('已删除');
            }}
          >
            删除
          </Button>
        </Space>
      ),
    },
  ];

  return (
    <div className="page">
      <div className="page-toolbar">
        <h1 className="page-title">知识库</h1>
        <Upload
          beforeUpload={(file) => {
            setList((prev) => [
              {
                id: `kb-${Date.now()}`,
                name: file.name,
                type: file.name.split('.').pop() || 'file',
                size: `${(file.size / 1024).toFixed(0)} KB`,
                status: 'uploading',
                updatedAt: new Date().toISOString(),
              },
              ...prev,
            ]);
            message.success('已开始上传');
            return false;
          }}
          showUploadList={false}
          accept=".pdf,.doc,.docx,.md,.txt"
        >
          <Button type="primary">上传资料</Button>
        </Upload>
      </div>

      <div className="card">
        <div style={{ marginBottom: 12, color: 'var(--color-text-tertiary)', fontSize: 13 }}>
          支持 pdf/doc/docx/md/txt，单文件 ≤100MB
        </div>
        {list.length === 0 ? (
          <EmptyGuide
            description="暂无资料"
            primaryText="上传资料"
            onPrimary={() => message.info('请点击右上角上传')}
          />
        ) : (
          <Table rowKey="id" columns={columns} dataSource={list} pagination={{ pageSize: 10 }} />
        )}
      </div>
    </div>
  );
}
