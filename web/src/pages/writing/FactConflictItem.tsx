import { Button, Input, List, Space, Tag, Typography } from 'antd';
import { useState } from 'react';
import type { ProjectFactCandidate, ProjectFactPublic } from '../../api/client';
import { addendumHint, normalizeCustomValue } from './factConflicts';
import styles from './factConflictItem.module.css';

export type FactResolvePayload =
  | { candidate_id: string }
  | { keep_current: true }
  | { custom_value: string };

function currentSourceLabel(fact: ProjectFactPublic): string {
  return fact.source_anchor === 'manual' ? '手动填写' : '当前已确认值';
}

function CandidateBlock({
  cand,
  busy,
  onPick,
}: {
  cand: ProjectFactCandidate;
  busy: boolean;
  onPick: () => void;
}) {
  const hint = addendumHint(cand.source_kind);
  return (
    <div className={styles.side}>
      <Space size={4} wrap>
        <Tag color="warning">{cand.source_label}</Tag>
        {cand.source_file_name ? (
          <Typography.Text type="secondary" ellipsis className={styles.file}>
            {cand.source_file_name}
          </Typography.Text>
        ) : null}
      </Space>
      <Typography.Paragraph className={styles.value}>{cand.candidate_value}</Typography.Paragraph>
      {hint ? <Typography.Text type="secondary">{hint}</Typography.Text> : null}
      <div>
        <Button size="small" type="primary" loading={busy} onClick={onPick}>
          采用此值
        </Button>
      </div>
    </div>
  );
}

/** 冲突事实：当前值与各候选并排展示，人工三选一裁决。 */
export function FactConflictItem({
  fact,
  label,
  busy,
  onResolve,
}: {
  fact: ProjectFactPublic;
  label: string;
  busy: boolean;
  onResolve: (payload: FactResolvePayload) => Promise<void>;
}) {
  const [custom, setCustom] = useState(false);
  const [draft, setDraft] = useState(fact.fact_value);
  const candidates = fact.candidates ?? [];
  const customValue = normalizeCustomValue(draft);

  return (
    <List.Item className={styles.item}>
      <Space direction="vertical" size={8} className={styles.body}>
        <Space size={8}>
          <span>{label}</span>
          <Tag color="error">有冲突</Tag>
        </Space>
        <div className={styles.grid}>
          <div className={styles.side}>
            <Tag>{currentSourceLabel(fact)}</Tag>
            <Typography.Paragraph className={styles.value}>
              {fact.fact_value || '（空）'}
            </Typography.Paragraph>
            <Typography.Text type="secondary">裁决前仍按此值撰写</Typography.Text>
            <div>
              <Button
                size="small"
                loading={busy}
                onClick={() => void onResolve({ keep_current: true })}
              >
                保留当前
              </Button>
            </div>
          </div>
          {candidates.map((cand) => (
            <CandidateBlock
              key={cand.id}
              cand={cand}
              busy={busy}
              onPick={() => void onResolve({ candidate_id: cand.id })}
            />
          ))}
        </div>
        {custom ? (
          <Space.Compact className={styles.custom}>
            <Input.TextArea
              value={draft}
              autoSize={{ minRows: 1, maxRows: 4 }}
              maxLength={2000}
              onChange={(e) => setDraft(e.target.value)}
            />
            <Button
              type="primary"
              loading={busy}
              disabled={!customValue}
              onClick={() => customValue && void onResolve({ custom_value: customValue })}
            >
              确认
            </Button>
          </Space.Compact>
        ) : (
          <Button size="small" type="link" onClick={() => setCustom(true)}>
            自定义
          </Button>
        )}
      </Space>
    </List.Item>
  );
}
