import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { useConfirm } from './useConfirm';

let ask: ReturnType<typeof useConfirm>['confirm'];
const Harness = () => {
  const { confirm, confirmDialog } = useConfirm();
  ask = confirm;
  return confirmDialog;
};

describe('useConfirm', () => {
  it('resolves with the answer', async () => {
    render(<Harness />);

    const yes = ask({ title: 'Delete it?', description: 'Gone for good.', confirmLabel: 'Delete' });
    const dialog = await screen.findByRole('dialog', { name: 'Delete it?' });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Delete' }));
    await expect(yes).resolves.toBe(true);
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());

    const no = ask({ title: 'Reset?', description: 'Edits are lost.', confirmLabel: 'Reset' });
    fireEvent.click(
      within(await screen.findByRole('dialog', { name: 'Reset?' })).getByRole('button', {
        name: 'Cancel',
      }),
    );
    await expect(no).resolves.toBe(false);
  });

  it('answers no when a newer question replaces it or the component goes away', async () => {
    const { unmount } = render(<Harness />);

    const first = ask({ title: 'First?', description: '', confirmLabel: 'OK' });
    const second = ask({ title: 'Second?', description: '', confirmLabel: 'OK' });
    await expect(first).resolves.toBe(false);
    expect(await screen.findByRole('dialog', { name: 'Second?' })).toBeInTheDocument();

    unmount();
    await expect(second).resolves.toBe(false);
  });
});
