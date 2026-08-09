import styles from './procurementScope.module.css';
import {
  categoryLabel,
  parseProcurementScope,
  type RequirementItemView,
} from './procurementScope';

export function ProcurementScopeList({ scope }: { scope: unknown }) {
  const parsed = parseProcurementScope(scope);
  if (!parsed.items.length && !parsed.summary) return null;

  const rows: RequirementItemView[] = parsed.items.slice(0, 40);

  return (
    <div className={styles.wrap}>
      <div className={styles.head}>采购需求 / 服务内容</div>
      {parsed.summary ? <p className={styles.summary}>{parsed.summary}</p> : null}
      {rows.length ? (
        <ol className={styles.list}>
          {rows.map((item, i) => (
            <li key={`${item.category}-${i}-${item.title.slice(0, 24)}`}>
              <span className={styles.tag}>{categoryLabel(item.category)}</span>
              <span className={styles.title}>{item.title}</span>
            </li>
          ))}
        </ol>
      ) : null}
      {parsed.items.length > rows.length ? (
        <div className={styles.more}>另有 {parsed.items.length - rows.length} 条未展开</div>
      ) : null}
    </div>
  );
}
