import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { Button } from './Button';
import { Modal } from './Modal';

const nextFrame = () => new Promise((resolve) => requestAnimationFrame(resolve));

const pressOutside = () => {
  const outside = screen.getByRole('dialog').querySelector('.overflow-y-auto') as HTMLElement;
  fireEvent.pointerDown(outside);
  fireEvent.mouseDown(outside);
  fireEvent.click(outside);
};

const pressEscape = () =>
  fireEvent.keyDown(document.activeElement ?? document.body, { key: 'Escape' });

describe('Modal', () => {
  it('is a named, described dialog with a close button', async () => {
    const onClose = vi.fn();
    render(
      <Modal open onClose={onClose} title="Move to project" description="Weekly sync">
        <p>Body</p>
      </Modal>,
    );

    const dialog = screen.getByRole('dialog', { name: 'Move to project' });
    expect(dialog).toHaveAccessibleDescription('Weekly sync');
    fireEvent.click(screen.getByRole('button', { name: 'Close' }));
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('closes on Escape and on a press outside the panel', async () => {
    const onClose = vi.fn();
    render(
      <Modal open onClose={onClose} title="Details">
        <p>Body</p>
      </Modal>,
    );
    await nextFrame();

    pressEscape();
    pressOutside();
    expect(onClose).toHaveBeenCalledTimes(2);
  });

  it('can keep presses outside from closing it, but not Escape', async () => {
    const onClose = vi.fn();
    render(
      <Modal open onClose={onClose} title="Settings" closeOnBackdrop={false}>
        <textarea aria-label="Draft" />
      </Modal>,
    );
    await nextFrame();

    pressOutside();
    expect(onClose).not.toHaveBeenCalled();
    expect(screen.getByRole('dialog')).toBeInTheDocument();

    // The ignored press must not turn a later Escape into an outside press.
    pressEscape();
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('ignores every way out while locked', async () => {
    const onClose = vi.fn();
    render(
      <Modal open onClose={onClose} title="Saving" locked>
        <p>Body</p>
      </Modal>,
    );
    await nextFrame();

    pressEscape();
    pressOutside();
    expect(screen.getByRole('button', { name: 'Close' })).toBeDisabled();
    expect(onClose).not.toHaveBeenCalled();
  });

  it('submits a form from a button in the footer', () => {
    const onSubmit = vi.fn((event: React.FormEvent) => event.preventDefault());
    render(
      <Modal
        open
        onClose={vi.fn()}
        title="New project"
        onSubmit={onSubmit}
        footer={
          <Button type="submit" variant="primary">
            Create
          </Button>
        }
      >
        <input aria-label="Name" />
      </Modal>,
    );

    fireEvent.click(screen.getByRole('button', { name: 'Create' }));
    expect(onSubmit).toHaveBeenCalledTimes(1);
  });

  it('focuses the field marked data-autofocus, also when another dialog was open before', async () => {
    const { rerender } = render(
      <Modal open onClose={vi.fn()} title="First">
        <p>Body</p>
      </Modal>,
    );
    await waitFor(() => expect(screen.getByRole('button', { name: 'Close' })).toHaveFocus());

    rerender(
      <Modal open={false} onClose={vi.fn()} title="First">
        <p>Body</p>
      </Modal>,
    );
    rerender(
      <Modal open onClose={vi.fn()} title="New project">
        <input aria-label="Name" data-autofocus />
      </Modal>,
    );
    await waitFor(() => expect(screen.getByRole('textbox', { name: 'Name' })).toHaveFocus());
  });
});
