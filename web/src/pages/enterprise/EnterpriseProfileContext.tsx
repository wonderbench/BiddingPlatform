import {
  useCallback,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react';
import { message } from 'antd';
import {
  ApiError,
  getEnterpriseProfile,
  putEnterpriseProfile,
  type EnterpriseProfilePublic,
} from '../../api/client';
import { EnterpriseProfileContext } from './useEnterpriseProfile';

export function EnterpriseProfileProvider({ children }: { children: ReactNode }) {
  const [loading, setLoading] = useState(true);
  const [profile, setProfile] = useState<EnterpriseProfilePublic | null>(null);

  // 仅挂载时调用一次，loading 初值已为 true，无需在 effect 内同步置位
  const reload = useCallback(async () => {
    try {
      const data = await getEnterpriseProfile();
      setProfile(data);
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '加载企业信息失败';
      message.error(msg);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    // 经微任务调度，保证 setState 发生在异步回调而非 effect 同步段
    void Promise.resolve().then(reload);
  }, [reload]);

  const saveBasicSection = useCallback(
    async (section: string, values: Record<string, unknown>) => {
      const prev = profile?.basic_json ?? {};
      const nextBasic = { ...prev, [section]: values };
      const data = await putEnterpriseProfile({ basic_json: nextBasic });
      setProfile(data);
    },
    [profile],
  );

  const saveCertificates = useCallback(async (rows: unknown[]) => {
    const data = await putEnterpriseProfile({ certificates_json: rows });
    setProfile(data);
  }, []);

  const savePersonnel = useCallback(async (rows: unknown[]) => {
    const data = await putEnterpriseProfile({ personnel_json: rows });
    setProfile(data);
  }, []);

  const savePerformance = useCallback(async (rows: unknown[]) => {
    const data = await putEnterpriseProfile({ performance_json: rows });
    setProfile(data);
  }, []);

  const saveFinance = useCallback(async (rows: unknown[]) => {
    const data = await putEnterpriseProfile({ finance_json: rows });
    setProfile(data);
  }, []);

  const value = useMemo(
    () => ({
      loading,
      profile,
      saveBasicSection,
      saveCertificates,
      savePersonnel,
      savePerformance,
      saveFinance,
    }),
    [
      loading,
      profile,
      saveBasicSection,
      saveCertificates,
      savePersonnel,
      savePerformance,
      saveFinance,
    ],
  );

  return (
    <EnterpriseProfileContext.Provider value={value}>{children}</EnterpriseProfileContext.Provider>
  );
}
