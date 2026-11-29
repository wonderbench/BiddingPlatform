import { STYLE_OPTS } from './styleOptions';

/** 目录风格选择卡片（对齐小晓样式卡片）。 */
export function StyleCards({
  value,
  disabled,
  onChange,
}: {
  value: string;
  disabled?: boolean;
  onChange: (v: string) => void;
}) {
  return (
    <div className="catalog-style-grid">
      {STYLE_OPTS.map((opt) => (
        <button
          key={opt.value}
          type="button"
          disabled={disabled}
          className={`catalog-style-card${value === opt.value ? ' is-active' : ''}`}
          onClick={() => onChange(opt.value)}
        >
          <span className="catalog-style-icon">{opt.icon}</span>
          <span className="catalog-style-title">{opt.label}</span>
          <span className="catalog-style-desc">{opt.desc}</span>
        </button>
      ))}
    </div>
  );
}
