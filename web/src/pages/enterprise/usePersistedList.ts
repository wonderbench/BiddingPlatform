import { useCallback, useEffect, useRef, useState } from 'react';
import { message } from 'antd';
import { ApiError } from '../../api/client';

/**
 * 企业资料列表：乐观更新 + 串行 PUT。
 * 失败回滚到最近一次成功落库的快照，避免快速增删时旧请求覆盖新数据。
 */
export function usePersistedList<T extends { id: string }>(
  source: unknown[] | undefined,
  persist: (rows: unknown[]) => Promise<void>,
): [T[], (updater: T[] | ((prev: T[]) => T[])) => void] {
  const [list, setList] = useState<T[]>([]);
  const chainRef = useRef(Promise.resolve());
  const committedRef = useRef<T[]>([]);

  useEffect(() => {
    if (source) {
      const rows = source as T[];
      setList(rows);
      committedRef.current = rows;
    }
  }, [source]);

  const setListPersist = useCallback(
    (updater: T[] | ((prev: T[]) => T[])) => {
      setList((prev) => {
        const next = typeof updater === 'function' ? updater(prev) : updater;
        chainRef.current = chainRef.current.then(async () => {
          try {
            await persist(next as unknown[]);
            committedRef.current = next;
          } catch (err) {
            setList(committedRef.current);
            message.error(err instanceof ApiError ? err.message : '保存失败');
          }
        });
        return next;
      });
    },
    [persist],
  );

  return [list, setListPersist];
}
