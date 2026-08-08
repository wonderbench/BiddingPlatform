import {
  FileSearchOutlined,
  FileTextOutlined,
  ProfileOutlined,
  RocketOutlined,
} from '@ant-design/icons';

const PIPELINE = [
  {
    title: '提取基础信息',
    desc: '上传招文并确认概况、评分与工程量清单',
    icon: <FileSearchOutlined />,
    tone: 'is-blue',
  },
  {
    title: '生成项目规划',
    desc: '基于招文生成可编辑的写作规划方案',
    icon: <RocketOutlined />,
    tone: 'is-cyan',
  },
  {
    title: '生成方案目录',
    desc: '按评分与目录依据生成技术方案目录',
    icon: <ProfileOutlined />,
    tone: 'is-green',
  },
  {
    title: '生成方案正文',
    desc: '按章撰写正文，确认后导出 DOCX',
    icon: <FileTextOutlined />,
    tone: 'is-orange',
  },
] as const;

/** 创建方案页管线说明：复用标书审核 intro 步骤卡片样式 */
export function WritingCreatePipeline() {
  return (
    <div className="audit-steps-row" style={{ marginBottom: 0, maxWidth: '100%' }}>
      {PIPELINE.map((step, index) => (
        <div key={step.title} className="audit-step-wrap">
          <div className={`audit-step-card ${step.tone}`}>
            <div className="audit-step-index">第{index + 1}步</div>
            <div className="audit-step-icon">{step.icon}</div>
            <div className="audit-step-title">{step.title}</div>
            <div className="audit-step-desc">{step.desc}</div>
          </div>
          {index < PIPELINE.length - 1 ? (
            <div className="audit-step-arrow" aria-hidden>
              →
            </div>
          ) : null}
        </div>
      ))}
    </div>
  );
}
