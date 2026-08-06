import { DownOutlined, ReloadOutlined, RightOutlined } from '@ant-design/icons';
import { Button, Dropdown, Input, Space, message } from 'antd';
import { useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { WritingFooterBar, WritingShell } from '../../layouts/WritingShell';

const refs = ['按技术评分项', '工程概况', '工程量清单'];

const planDraft = `道路综合养护项目技术实施规划

一、项目概况与总体目标
本项目位于上海市浦东新区唐镇，服务期自 2026 年 9 月起共 1 年。养护范围涵盖镇级道路 55 条及相关附属设施，工作内容包括市政、绿化、排水等综合养护。

质量目标：严格遵循 JTGH10-2009 等规范要求，路面状况指数、桥梁技术状况等级达到约定指标。

二、组织机构与资源配置
1. 人员配置
成立项目部，配置项目经理、技术负责人等管理岗位，明确岗位职责与到岗要求。`;

export function WritingPlanPage() {
  const { id = 'bid-001' } = useParams();
  const navigate = useNavigate();
  const [activeRef, setActiveRef] = useState(refs[0]);
  const [content, setContent] = useState(planDraft);

  return (
    <WritingShell
      step="plan"
      bidId={id}
      reached="plan"
      footer={
        <WritingFooterBar
          left={
            <Dropdown
              menu={{
                items: [
                  {
                    key: 'extract',
                    label: '提取基础信息',
                    onClick: () => navigate(`/bids/${id}/extract`),
                  },
                ],
              }}
            >
              <Button icon={<DownOutlined />}>回退</Button>
            </Dropdown>
          }
          center={
            <Space>
              <Button
                icon={<ReloadOutlined />}
                onClick={() => {
                  setContent(planDraft);
                  message.success('已重编');
                }}
              >
                重编
              </Button>
              <Button type="primary" size="large" onClick={() => navigate(`/bids/${id}/outline`)}>
                下一步：生成方案目录
              </Button>
            </Space>
          }
        />
      }
    >
      <div className="writing-split has-aside">
        <aside className="wc-side-nav">
          <div className="wc-side-title">道路综合养护</div>
          {refs.map((item) => (
            <button
              key={item}
              type="button"
              className={`wc-side-item ${activeRef === item ? 'is-active' : ''}`}
              onClick={() => setActiveRef(item)}
            >
              <span>{item}</span>
              <RightOutlined />
            </button>
          ))}
        </aside>

        <div className="wc-doc-panel">
          <div className="wc-doc-head">
            <strong>项目规划</strong>
            <span className="meta">{content.length}/8000</span>
          </div>
          <Input.TextArea
            value={content}
            onChange={(e) => setContent(e.target.value.slice(0, 8000))}
            className="wc-doc-editor"
            autoSize={{ minRows: 22 }}
          />
        </div>
      </div>
    </WritingShell>
  );
}
