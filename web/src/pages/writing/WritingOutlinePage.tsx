import {
  CopyOutlined,
  DeleteOutlined,
  DiffOutlined,
  DownOutlined,
  HolderOutlined,
  PlusOutlined,
  ReloadOutlined,
  RightOutlined,
} from '@ant-design/icons';
import { Button, Dropdown, Space, Tree, message } from 'antd';
import type { DataNode } from 'antd/es/tree';
import { useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { WritingFooterBar, WritingShell } from '../../layouts/WritingShell';

const chapters = [
  { title: '第1章 养护质量', key: 'c1' },
  { title: '第2章 内业资料', key: 'c2' },
  { title: '第3章 标准化管理', key: 'c3' },
  { title: '第4章 网格化与投诉处置', key: 'c4' },
];

const treeData: DataNode[] = [
  {
    key: '1',
    title: '一、养护质量',
    children: [
      {
        key: '1-1',
        title: '（一）清扫保洁',
        children: [
          {
            key: '1-1-1',
            title: '1. 垃圾废料清运闭环管理',
            children: [{ key: '1-1-1-1', title: '(1) 清运路线规划与时段安排' }],
          },
        ],
      },
      { key: '1-2', title: '（二）路面病害处置' },
    ],
  },
  {
    key: '2',
    title: '二、内业资料',
    children: [{ key: '2-1', title: '（一）台账与巡查记录' }],
  },
];

function NodeTitle({ title }: { title: string }) {
  return (
    <div className="outline-row">
      <span className="outline-row-title">{title}</span>
      <span className="outline-row-actions">
        <Button type="link" size="small" icon={<PlusOutlined />}>
          增加节点
        </Button>
        <Button type="link" size="small">
          目录优化
        </Button>
        <Button type="link" size="small" icon={<DiffOutlined />}>
          差异化
        </Button>
        <Button type="text" size="small" danger icon={<DeleteOutlined />} />
        <HolderOutlined className="drag-handle" />
      </span>
    </div>
  );
}

function mapTree(nodes: DataNode[]): DataNode[] {
  return nodes.map((n) => ({
    ...n,
    title: <NodeTitle title={String(n.title)} />,
    children: n.children ? mapTree(n.children) : undefined,
  }));
}

export function WritingOutlinePage() {
  const { id = 'bid-001' } = useParams();
  const navigate = useNavigate();
  const [expandedChapters, setExpandedChapters] = useState(true);

  return (
    <WritingShell
      step="outline"
      bidId={id}
      reached="outline"
      footer={
        <WritingFooterBar
          left={
            <Dropdown
              menu={{
                items: [
                  {
                    key: 'plan',
                    label: '生成项目规划',
                    onClick: () => navigate(`/bids/${id}/plan`),
                  },
                ],
              }}
            >
              <Button icon={<DownOutlined />}>回退</Button>
            </Dropdown>
          }
          center={
            <Space>
              <Button icon={<ReloadOutlined />} onClick={() => message.success('已重新生成')}>
                重新生成
              </Button>
              <Button icon={<DiffOutlined />}>一键差异化</Button>
              <Button type="primary" size="large" onClick={() => navigate(`/bids/${id}/write`)}>
                下一步：生成方案正文
              </Button>
            </Space>
          }
          right={<Button onClick={() => message.success('已保存')}>保存</Button>}
        />
      }
    >
      <div className="writing-split has-aside">
        <aside className="wc-side-nav">
          <div className="wc-side-title">道路综合养护</div>
          <div className="wc-side-group">
            <button
              type="button"
              className="wc-side-group-head"
              onClick={() => setExpandedChapters((v) => !v)}
            >
              <span>目录编写方向</span>
              <RightOutlined rotate={expandedChapters ? 90 : 0} />
            </button>
            {expandedChapters
              ? chapters.map((c) => (
                  <div key={c.key} className="wc-side-sub">
                    <span>{c.title}</span>
                    <Button type="link" size="small">
                      修改
                    </Button>
                  </div>
                ))
              : null}
          </div>
          {['按技术评分项', '工程概况', '工程量清单'].map((item) => (
            <button key={item} type="button" className="wc-side-item">
              <span>{item}</span>
              <RightOutlined />
            </button>
          ))}
        </aside>

        <div className="wc-doc-panel">
          <div className="wc-doc-head">
            <Space>
              <strong>预览目录</strong>
              <Dropdown menu={{ items: [{ key: '1', label: '全部展开' }, { key: '2', label: '全部折叠' }] }}>
                <Button size="small">
                  层级操作 <DownOutlined />
                </Button>
              </Dropdown>
              <Button size="small" icon={<CopyOutlined />}>
                复制目录
              </Button>
              <Button size="small" danger icon={<DeleteOutlined />}>
                删除目录
              </Button>
            </Space>
            <div className="outline-stats">
              <span>全部节点 570</span>
              <span>正文节点 459</span>
              <span>预估字数 550,800</span>
              <span>预估页数 882</span>
            </div>
          </div>
          <div className="outline-tree-wrap">
            <Tree
              showLine
              defaultExpandAll
              selectable={false}
              treeData={mapTree(treeData)}
              blockNode
            />
          </div>
        </div>
      </div>
    </WritingShell>
  );
}
