import { Input, Select } from 'antd';
import type { KnowledgeItemPublic } from '../../api/client';
import { CATEGORY_LABELS, KNOWLEDGE_CATEGORY_KEYS } from './knowledgeLabels';
import styles from './KnowledgeToolbar.module.css';

const STATUS_OPTIONS: { value: KnowledgeItemPublic['status']; label: string }[] = [
  { value: 'ready', label: '就绪' },
  { value: 'processing', label: '解析中' },
  { value: 'failed', label: '失败' },
];

type Props = {
  searchInput: string;
  onSearchInputChange: (v: string) => void;
  onSearch: (v: string) => void;
  status: KnowledgeItemPublic['status'] | undefined;
  onStatusChange: (v: KnowledgeItemPublic['status'] | undefined) => void;
  category: string | undefined;
  onCategoryChange: (v: string | undefined) => void;
  showCategorySelect: boolean;
};

export function KnowledgeToolbar({
  searchInput,
  onSearchInputChange,
  onSearch,
  status,
  onStatusChange,
  category,
  onCategoryChange,
  showCategorySelect,
}: Props) {
  const categoryOptions = [
    ...KNOWLEDGE_CATEGORY_KEYS.map((key) => ({
      value: key,
      label: CATEGORY_LABELS[key],
    })),
  ];

  return (
    <div className={styles.toolbar}>
      <Input.Search
        allowClear
        placeholder="检索标题或正文"
        className={styles.search}
        value={searchInput}
        onChange={(e) => onSearchInputChange(e.target.value)}
        onSearch={onSearch}
      />
      <Select
        allowClear
        placeholder="状态"
        className={styles.select}
        value={status}
        options={STATUS_OPTIONS}
        onChange={(v) => onStatusChange(v)}
      />
      {showCategorySelect ? (
        <Select
          allowClear
          placeholder="分类"
          className={styles.select}
          value={category}
          options={categoryOptions}
          onChange={(v) => onCategoryChange(v)}
        />
      ) : null}
    </div>
  );
}
