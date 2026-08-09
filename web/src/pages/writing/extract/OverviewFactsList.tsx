import type { OverviewFacts } from './overviewFacts';
import { overviewFactsRows } from './overviewFacts';
import styles from './overviewFacts.module.css';

export function OverviewFactsList({ facts }: { facts: OverviewFacts }) {
  const rows = overviewFactsRows(facts);
  if (!rows.length) return null;
  return (
    <dl className={styles.facts}>
      {rows.map((row) => (
        <div key={row.label} className={styles.row}>
          <dt>{row.label}</dt>
          <dd>{row.value}</dd>
        </div>
      ))}
    </dl>
  );
}
