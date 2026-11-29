import {
  AppstoreOutlined,
  ExperimentOutlined,
  HighlightOutlined,
  SafetyCertificateOutlined,
  ThunderboltOutlined,
} from '@ant-design/icons';
import { Modal, Segmented, Select } from 'antd';
import type { ReactNode } from 'react';
import { useState } from 'react';
import { useResetKey } from '../hooks/useResetKey';

/** 与后端 _CATALOG_STYLE_HINTS 码值对齐（存 meta 不带「型」） */
const STYLE_OPTS: {
  value: string;
  label: string;
  desc: string;
  icon: ReactNode;
}[] = [
  { value: '通用', label: '通用型', desc: '均衡规范通用结构', icon: <AppstoreOutlined /> },
  { value: '简洁', label: '简洁型', desc: '精简表达突出重点', icon: <HighlightOutlined /> },
  { value: '专业', label: '专业型', desc: '行业术语专业表达', icon: <ExperimentOutlined /> },
  { value: '拆解', label: '拆解型', desc: '优势导向强竞争性', icon: <ThunderboltOutlined /> },
  { value: '承诺', label: '承诺型', desc: '严谨精密结构清晰', icon: <SafetyCertificateOutlined /> },
];

const LEVEL_OPTS = [3, 4, 5, 6, 7].map((n) => ({
  value: n,
  label: `${n}级`,
}));

export type CatalogConfigValues = {
  catalog_style: string;
  catalog_level: number;
  chapter_depths: Record<string, number>;
  /** 与 depths 下标对齐的章标题（评分项/目录依据），供 outline prompt 消费 */
  catalog_chapters: string[];
};

type Props = {
  open: boolean;
  confirmLoading?: boolean;
  /** 已解析的分章标题（评分项或目录依据），勿传规划稿大标题 */
  chapters: string[];
  initialStyle?: string;
  initialLevel?: number;
  initialDepths?: Record<string, number> | null;
  onCancel: () => void;
  onOk: (values: CatalogConfigValues) => void;
};

/**
 * Step2→3 出门：目录风格 / 全局层级 / 分章深度（对齐小晓配置思路，无 VIP）。
 */
export function CatalogConfigModal(props: Props) {
  const key = useResetKey(props.open, [
    props.initialStyle,
    props.initialLevel,
    props.initialDepths,
    props.chapters,
  ]);
  return <CatalogConfigModalContent key={key} {...props} />;
}

function buildInitialDepths(
  chapters: string[],
  initialDepths: Record<string, number> | null | undefined,
  globalLevel: number,
) {
  const depths: Record<string, number> = {};
  const overrides = new Set<string>();
  chapters.forEach((_, idx) => {
    const key = String(idx);
    const saved = initialDepths?.[key];
    if (typeof saved === 'number' && saved >= 3 && saved <= 7) {
      depths[key] = saved;
      if (saved !== globalLevel) overrides.add(key);
    } else {
      depths[key] = globalLevel;
    }
  });
  return { depths, overrides };
}

function CatalogConfigModalContent({
  open,
  confirmLoading,
  chapters,
  initialStyle = '通用',
  initialLevel = 3,
  initialDepths,
  onCancel,
  onOk,
}: Props) {
  // 外层以 key 在打开/入参变化时重挂载，初值即重置结果
  const globalLevel = initialLevel >= 3 && initialLevel <= 7 ? initialLevel : 3;
  const [initial] = useState(() => buildInitialDepths(chapters, initialDepths, globalLevel));
  const [style, setStyle] = useState(initialStyle || '通用');
  const [level, setLevel] = useState(globalLevel);
  const [depths, setDepths] = useState<Record<string, number>>(initial.depths);
  /** 用户手改过的章序，改全局层级时不再覆盖 */
  const [overrides, setOverrides] = useState<Set<string>>(initial.overrides);

  const onGlobalLevel = (value: string | number) => {
    const n = Number(value);
    if (!Number.isFinite(n)) return;
    setLevel(n);
    setDepths((prev) => {
      const next = { ...prev };
      chapters.forEach((_, idx) => {
        const key = String(idx);
        if (!overrides.has(key)) next[key] = n;
      });
      return next;
    });
  };

  const onChapterLevel = (key: string, n: number) => {
    setDepths((prev) => ({ ...prev, [key]: n }));
    setOverrides((prev) => new Set(prev).add(key));
  };

  return (
    <Modal
      className="catalog-config-modal"
      title="方案目录生成配置"
      open={open}
      width={720}
      onCancel={onCancel}
      onOk={() =>
        onOk({
          catalog_style: style,
          catalog_level: level,
          chapter_depths: depths,
          catalog_chapters: chapters,
        })
      }
      confirmLoading={confirmLoading}
      okText="生成方案目录"
      destroyOnClose
    >
      <div className="catalog-config-section">
        <div className="catalog-config-label">目录风格</div>
        <div className="catalog-style-grid">
          {STYLE_OPTS.map((opt) => (
            <button
              key={opt.value}
              type="button"
              className={`catalog-style-card${style === opt.value ? ' is-active' : ''}`}
              onClick={() => setStyle(opt.value)}
            >
              <span className="catalog-style-icon">{opt.icon}</span>
              <span className="catalog-style-title">{opt.label}</span>
              <span className="catalog-style-desc">{opt.desc}</span>
            </button>
          ))}
        </div>
      </div>

      <div className="catalog-config-section">
        <div className="catalog-config-label">目录层级配置</div>
        <Segmented
          block
          options={LEVEL_OPTS}
          value={level}
          onChange={onGlobalLevel}
        />
        {chapters.length > 0 ? (
          <div className="catalog-chapter-list">
            {chapters.map((title, idx) => {
              const key = String(idx);
              return (
                <div key={key} className="catalog-chapter-row">
                  <div className="catalog-chapter-meta">
                    <span className="catalog-chapter-index">第{idx + 1}章</span>
                    <span className="catalog-chapter-title" title={title}>
                      {title}
                    </span>
                  </div>
                  <Select
                    size="small"
                    style={{ width: 88 }}
                    value={depths[key] ?? level}
                    options={LEVEL_OPTS}
                    onChange={(n) => onChapterLevel(key, n)}
                  />
                </div>
              );
            })}
          </div>
        ) : (
          <div className="catalog-chapter-empty meta">
            暂无分章依据（评分项/目录），将仅按全局层级生成。
          </div>
        )}
      </div>
    </Modal>
  );
}
