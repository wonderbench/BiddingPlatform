import { useCallback, useEffect, useState } from 'react';
import { message } from 'antd';
import { ApiError } from '../../api/client';

export function usePersistedList<T extends { id: string }>(
  source: unknown[] | undefined,
  persist: (rows: unknown[]) => Promise<void>,
): [T[], (updater: T[] | ((prev: T[]) => T[])) => void] {
  const [list, setList] = useState<T[]>([]);

  useEffect(() => {
    if (source) {
      setList(source as T[]);
    }
  }, [source]);

  const setListPersist = useCallback(
    (updater: T[] | ((prev: T[]) => T[])) => {
      setList((prev) => {
        const next = typeof updater === 'function' ? updater(prev) : updater;
        void persist(next as unknown[]).catch((err) => {
          message.error(err instanceof ApiError ? err.message : '保存失败');
        });
        return next;
      });
    },
    [persist],
  );

  return [list, setListPersist];
}
