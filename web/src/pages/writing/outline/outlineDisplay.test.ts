import { describe, expect, it } from 'vitest';
import type { OutlineDirectionPublic, OutlineNodePublic } from '../../../api/client';
import {
  outlineStatusHint,
  pickDisplayDirections,
  pickDisplayTree,
  updateTitleInTree,
} from './outlineDisplay';

const node = (id: string, children: OutlineNodePublic[] = []): OutlineNodePublic => ({
  id,
  parent_id: null,
  title: id,
  level: 1,
  target_words: 0,
  sort: 0,
  score_refs: null,
  children,
});

describe('pickDisplayTree', () => {
  const formal = [node('f')];
  const preview = [node('p')];
  it('方向/目录生成中即使预览为空也不回落正式树', () => {
    expect(
      pickDisplayTree({ watching: true, genPhase: 'tree', previewUnpublished: false, preview: [], formal }),
    ).toEqual([]);
  });
  it('未发布预览非空时展示预览', () => {
    expect(
      pickDisplayTree({ watching: false, genPhase: 'idle', previewUnpublished: true, preview, formal }),
    ).toBe(preview);
  });
  it('空闲且无预览时展示正式树', () => {
    expect(
      pickDisplayTree({ watching: false, genPhase: 'idle', previewUnpublished: false, preview, formal }),
    ).toBe(formal);
  });
});

describe('pickDisplayDirections', () => {
  it('预览为空回落正式方向', () => {
    const formal = [{ id: 'd' }] as OutlineDirectionPublic[];
    expect(pickDisplayDirections({ watching: true, previewUnpublished: true, preview: [], formal })).toBe(formal);
  });
});

describe('outlineStatusHint', () => {
  it('重连优先于取消，取消优先于阶段提示', () => {
    expect(outlineStatusHint('tree', true)).toBe('正在取消，即将停止输出…');
    expect(outlineStatusHint('reconnecting', true)).toContain('连接中断');
    expect(outlineStatusHint('idle', false)).toBeNull();
  });
});

describe('updateTitleInTree', () => {
  it('只改目标节点标题', () => {
    const next = updateTitleInTree([node('a', [node('b')])], 'b', 'X');
    expect(next[0].children?.[0].title).toBe('X');
    expect(next[0].title).toBe('a');
  });
});
