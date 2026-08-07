import {
  createContext,
  useCallback,
  useContext,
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

type EnterpriseProfileContextValue = {
  loading: boolean;
  profile: EnterpriseProfilePublic | null;
  saveBasicSection: (section: string, values: Record<string, unknown>) => Promise<void>;
  saveCertificates: (rows: unknown[]) => Promise<void>;
  savePersonnel: (rows: unknown[]) => Promise<void>;
  savePerformance: (rows: unknown[]) => Promise<void>;
  saveFinance: (rows: unknown[]) => Promise<void>;
};

const EnterpriseProfileContext = createContext<EnterpriseProfileContextValue | null>(null);

export function EnterpriseProfileProvider({ children }: { children: ReactNode }) {
  const [loading, setLoading] = useState(true);
  const [profile, setProfile] = useState<EnterpriseProfilePublic | null>(null);

  const reload = useCallback(async () => {
    setLoading(true);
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
    void reload();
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

export function useEnterpriseProfile(): EnterpriseProfileContextValue {
  const ctx = useContext(EnterpriseProfileContext);
  if (!ctx) {
    throw new Error('useEnterpriseProfile must be used within EnterpriseProfileProvider');
  }
  return ctx;
}
