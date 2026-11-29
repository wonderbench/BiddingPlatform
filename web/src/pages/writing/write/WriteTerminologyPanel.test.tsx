import { App } from 'antd';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import * as client from '../../../api/client';
import { WriteTerminologyPanel } from './WriteTerminologyPanel';

vi.mock('../../../api/client', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../../api/client')>()),
  checkChapterTerminology: vi.fn(),
}));

const check = vi.mocked(client.checkChapterTerminology);

afterEach(() => vi.clearAllMocks());

describe('WriteTerminologyPanel', () => {
  it('打开时检查一次，关闭再打开会重新检查', async () => {
    check.mockResolvedValue({ applicable: false } as never);
    render(
      <App>
        <WriteTerminologyPanel projectId="p1" currentChapterId="c1" />
      </App>,
    );
    expect(check).not.toHaveBeenCalled();

    await userEvent.click(screen.getByRole('button', { name: /术语检查/ }));
    await waitFor(() => expect(check).toHaveBeenCalledTimes(1));
    expect(await screen.findByText('当前项目行业未启用术语检查')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: /Close/i }));
    await userEvent.click(screen.getByRole('button', { name: /术语检查/ }));
    await waitFor(() => expect(check).toHaveBeenCalledTimes(2));
  });
});
