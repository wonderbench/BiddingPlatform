import { createContext, useContext } from 'react';
import type { EnterpriseProfilePublic } from '../../api/client';

export type EnterpriseProfileContextValue = {
  loading: boolean;
  profile: EnterpriseProfilePublic | null;
  saveBasicSection: (section: string, values: Record<string, unknown>) => Promise<void>;
  saveCertificates: (rows: unknown[]) => Promise<void>;
  savePersonnel: (rows: unknown[]) => Promise<void>;
  savePerformance: (rows: unknown[]) => Promise<void>;
  saveFinance: (rows: unknown[]) => Promise<void>;
};

export const EnterpriseProfileContext = createContext<EnterpriseProfileContextValue | null>(null);

export function useEnterpriseProfile(): EnterpriseProfileContextValue {
  const ctx = useContext(EnterpriseProfileContext);
  if (!ctx) {
    throw new Error('useEnterpriseProfile must be used within EnterpriseProfileProvider');
  }
  return ctx;
}
