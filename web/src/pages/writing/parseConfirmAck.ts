import { ApiError } from '../../api/client';

export type ParseConfirmAckPayload = {
  acknowledge_empty_scores: boolean;
  acknowledge_low_confidence: boolean;
};

/** 从 confirm 失败中解析需确认的闸门；两道闸同时存在时须一次性全部确认（避免互相卡死）。 */
export function resolveRequiredAcknowledgements(err: unknown): string[] {
  if (!(err instanceof ApiError)) return [];
  const fromData = (err.data as { required_acknowledgements?: unknown } | undefined)
    ?.required_acknowledgements;
  if (Array.isArray(fromData)) return fromData as string[];
  if (err.code === 40041) return ['empty_scores'];
  if (err.code === 40043) return ['low_confidence'];
  if (err.code === 40047) return ['empty_scores', 'low_confidence'];
  return [];
}

export function buildAckPayload(required: string[]): ParseConfirmAckPayload {
  return {
    acknowledge_empty_scores: required.includes('empty_scores'),
    acknowledge_low_confidence: required.includes('low_confidence'),
  };
}
