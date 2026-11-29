import { FileProtectOutlined, PlusOutlined } from '@ant-design/icons';
import { Button } from 'antd';
import { STEP_META } from './auditMeta';

/** 未选中项目时的四步引导。 */
export function AuditIntro({ onCreate }: { onCreate: () => void }) {
  return (
    <div className="audit-intro">
      <div className="audit-intro-badge">
        <FileProtectOutlined /> 独立质检
      </div>
      <h2 className="audit-intro-title">
        投标文件 <span>深度解析报告</span>
      </h2>
      <p className="audit-intro-desc">四步极简操作，自动生成专业质检报告</p>

      <div className="audit-steps-row">
        {STEP_META.map((step, index) => (
          <div key={step.title} className="audit-step-wrap">
            <div className={`audit-step-card ${step.tone}`}>
              <div className="audit-step-index">第{index + 1}步</div>
              <div className="audit-step-icon">{step.icon}</div>
              <div className="audit-step-title">{step.title}</div>
              <div className="audit-step-desc">{step.desc}</div>
            </div>
            {index < STEP_META.length - 1 ? (
              <div className="audit-step-arrow" aria-hidden>
                →
              </div>
            ) : null}
          </div>
        ))}
      </div>

      <Button type="primary" size="large" icon={<PlusOutlined />} onClick={onCreate}>
        新建质检项目
      </Button>
    </div>
  );
}
