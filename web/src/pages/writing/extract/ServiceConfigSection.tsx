import { CheckOutlined, DownOutlined } from '@ant-design/icons';
import { extractModes, modelOptions } from './entryOptions';
import type { EntryDraft } from './useEntryDraft';

/** 服务配置：提取方式与模型档位（默认收起） */
export function ServiceConfigSection({
  d,
}: {
  d: EntryDraft;
}) {
  const {
    extractMode,
    setExtractMode,
    model,
    setModel,
    svcConfigOpen,
    setSvcConfigOpen,
  } = d;
  return (
    <section className="wc-block">
      <button
        type="button"
        className={`svc-config-trigger ${svcConfigOpen ? 'is-open' : ''}`}
        aria-expanded={svcConfigOpen}
        onClick={() => setSvcConfigOpen((v) => !v)}
      >
        <div className="wc-section-title">
          <span className="wc-section-mark" />
          服务配置
        </div>
        <span className="svc-config-trigger-right">
          {!svcConfigOpen ? (
            <span className="meta">
              {extractModes.find((m) => m.key === extractMode)?.title} ·{' '}
              {modelOptions.find((m) => m.key === model)?.title}
            </span>
          ) : null}
          <DownOutlined className="svc-config-chevron" />
        </span>
      </button>
      {svcConfigOpen ? (
        <div className="svc-config">
          <div className="svc-config-group">
            <div className="svc-config-label">提取方式</div>
            <div className="svc-config-row is-extract">
              {extractModes.map((item) => (
                <button
                  key={item.key}
                  type="button"
                  className={`svc-card ${extractMode === item.key ? 'is-active' : ''}`}
                  onClick={() => setExtractMode(item.key)}
                >
                  {extractMode === item.key ? (
                    <span className="svc-card-check">
                      <CheckOutlined />
                    </span>
                  ) : null}
                  <span className="svc-card-head">
                    <span className="svc-card-icon">{item.icon}</span>
                    <span className="svc-card-title">{item.title}</span>
                  </span>
                  <span className="svc-card-desc">{item.desc}</span>
                </button>
              ))}
            </div>
          </div>
          <div className="svc-config-group">
            <div className="svc-config-label">模型</div>
            <div className="svc-config-row is-model">
              {modelOptions.map((item) => (
                <button
                  key={item.key}
                  type="button"
                  className={`svc-card ${model === item.key ? 'is-active' : ''}`}
                  onClick={() => setModel(item.key)}
                >
                  {model === item.key ? (
                    <span className="svc-card-check">
                      <CheckOutlined />
                    </span>
                  ) : null}
                  <span className="svc-card-head">
                    <span className="svc-card-icon">{item.icon}</span>
                    <span className="svc-card-title">{item.title}</span>
                  </span>
                  <span className="svc-card-desc">{item.desc}</span>
                </button>
              ))}
            </div>
          </div>
        </div>
      ) : null}
    </section>
  );
}
