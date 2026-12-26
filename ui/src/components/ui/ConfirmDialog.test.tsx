import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { ConfirmDialog } from './ConfirmDialog';

const renderDialog = (overrides: Partial<React.ComponentProps<typeof ConfirmDialog>> = {}) => {
  const onConfirm = vi.fn();
  const onCancel = vi.fn();
  const view = render(
    <ConfirmDialog
      open
      title="Delete it?"
      description="Gone for good."
      confirmLabel="Delete"
      onConfirm={onConfirm}
      onCancel={onCancel}
      {...overrides}
    />,
  );
  return { onConfirm, onCancel, ...view };
};

// headlessui closes on a press that starts and ends outside the panel, once the frame
// after opening has passed.
const nextFrame = () => new Promise((resolve) => requestAnimationFrame(resolve));

const clickOutside = () => {
  const outside = screen.getByRole('dialog').querySelector('.overflow-y-auto') as HTMLElement;
  fireEvent.pointerDown(outside);
  fireEvent.mouseDown(outside);
  fireEvent.click(outside);
};

describe('ConfirmDialog', () => {
  it('renders nothing when closed', () => {
    renderDialog({ open: false });
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('names and describes the dialog', () => {
    renderDialog();
    const dialog = screen.getByRole('dialog', { name: 'Delete it?' });
    expect(dialog).toHaveAccessibleDescription('Gone for good.');
  });

  it('focuses Cancel so Enter never confirms by accident', async () => {
    renderDialog();
    await waitFor(() => expect(screen.getByRole('button', { name: 'Cancel' })).toHaveFocus());
  });

  it('confirms, cancels, and closes on Escape and outside clicks', async () => {
    const { onConfirm, onCancel } = renderDialog();
    await nextFrame();

    fireEvent.click(screen.getByRole('button', { name: 'Delete' }));
    expect(onConfirm).toHaveBeenCalledTimes(1);

    fireEvent.keyDown(document.activeElement ?? document.body, { key: 'Escape' });
    clickOutside();
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(onCancel).toHaveBeenCalledTimes(3);
  });

  it('returns focus to whatever opened it', async () => {
    const opener = document.createElement('button');
    document.body.appendChild(opener);
    opener.focus();

    const { rerender } = renderDialog();
    await waitFor(() => expect(screen.getByRole('button', { name: 'Cancel' })).toHaveFocus());

    rerender(
      <ConfirmDialog
        open={false}
        title="Delete it?"
        description="Gone for good."
        confirmLabel="Delete"
        onConfirm={vi.fn()}
        onCancel={vi.fn()}
      />,
    );
    await waitFor(() => expect(opener).toHaveFocus());
    opener.remove();
  });

  it('ignores dismissal while busy', async () => {
    const { onCancel } = renderDialog({ busy: true });
    await nextFrame();

    fireEvent.keyDown(document.activeElement ?? document.body, { key: 'Escape' });
    clickOutside();

    expect(onCancel).not.toHaveBeenCalled();
    expect(screen.getByRole('button', { name: 'Working…' })).toBeDisabled();
  });
});
