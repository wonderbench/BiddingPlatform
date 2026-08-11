import styles from './procurementScope.module.css';
import {
  categoryLabel,
  parseProcurementScope,
  type RequirementItemView,
} from './procurementScope';

type Variant = 'card' | 'aside';

export function ProcurementScopeList({
  scope,
  variant = 'card',
}: {
  scope: unknown;
  /** card：卡片内摘要；aside：侧栏查看全文（含 detail） */
  variant?: Variant;
}) {
  const parsed = parseProcurementScope(scope);
  if (!parsed.items.length && !parsed.summary) return null;

  const rows: RequirementItemView[] =
    variant === 'aside' ? parsed.items : parsed.items.slice(0, 12);
  const showDetail = variant === 'aside';

  return (
    <div className={variant === 'aside' ? styles.asideWrap : styles.wrap}>
      <div className={styles.head}>
        采购需求 / 服务内容
        {parsed.items.length ? (
          <span className={styles.count}>（{parsed.items.length} 项）</span>
        ) : null}
      </div>
      {parsed.summary ? <p className={styles.summary}>{parsed.summary}</p> : null}
      {rows.length ? (
        <ol className={styles.list}>
          {rows.map((item, i) => (
            <li key={`${item.category}-${i}-${item.title.slice(0, 24)}`}>
              <div>
                <span className={styles.tag}>{categoryLabel(item.category)}</span>
                <span className={styles.title}>{item.title}</span>
              </div>
              {showDetail && item.detail && item.detail !== item.title ? (
                <div className={styles.detail}>{item.detail}</div>
              ) : null}
            </li>
          ))}
        </ol>
      ) : null}
      {variant === 'card' && parsed.items.length > rows.length ? (
        <div className={styles.more}>
          另有 {parsed.items.length - rows.length} 条，点「查看」展开
        </div>
      ) : null}
    </div>
  );
}
