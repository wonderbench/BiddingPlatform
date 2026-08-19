import type { WritingStep } from '../../layouts/WritingShell';

/** 将服务端 current_step 映射为顶部 Steps 可点击的最远写作阶段 */
export function resolveReachedWritingStep(
  currentStep: string | null | undefined,
): WritingStep {
  if (currentStep === 'write' || currentStep === 'export') return 'write';
  if (currentStep === 'outline') return 'outline';
  if (currentStep === 'draft' || currentStep === 'extract') return 'extract';
  return 'plan';
}
