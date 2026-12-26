import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { ToastProvider } from './Toast';
import type { ToastOptions } from './toastContext';
import { useToast } from '../../hooks/useToast';

let api: ReturnType<typeof useToast>;
const Capture = () => {
  api = useToast();
  return null;
};

const show = (options: ToastOptions) => {
  let id = '';
  act(() => {
    id = api.show(options);
  });
  return id;
};

describe('toasts', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    render(
      <ToastProvider>
        <Capture />
      </ToastProvider>,
    );
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('closes on its own when the time is up', () => {
    const onClose = vi.fn();
    show({ message: 'Saved', duration: 3000, onClose });
    expect(screen.getByText('Saved')).toBeInTheDocument();

    act(() => vi.advanceTimersByTime(2999));
    expect(onClose).not.toHaveBeenCalled();
    act(() => vi.advanceTimersByTime(1));
    expect(onClose).toHaveBeenCalledWith('timeout');
    expect(screen.queryByText('Saved')).not.toBeInTheDocument();
  });

  it('runs its action once and says so', () => {
    const onAction = vi.fn();
    const onClose = vi.fn();
    show({ message: 'Deleted', action: { label: 'Undo', onAction }, onClose });

    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    expect(onAction).toHaveBeenCalledTimes(1);
    expect(onClose).toHaveBeenCalledWith('action');
    act(() => vi.advanceTimersByTime(10000));
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('can be dismissed by the user or the caller', () => {
    const first = vi.fn();
    const second = vi.fn();
    show({ message: 'One', onClose: first });
    const id = show({ message: 'Two', onClose: second });

    fireEvent.click(screen.getAllByRole('button', { name: 'Dismiss' })[0]);
    expect(first).toHaveBeenCalledWith('dismiss');
    act(() => api.dismiss(id));
    expect(second).toHaveBeenCalledWith('dismiss');
  });

  it('waits while the pointer rests on it', () => {
    const onClose = vi.fn();
    show({ message: 'Deleted', duration: 1000, onClose });

    fireEvent.mouseEnter(screen.getByText('Deleted').parentElement as HTMLElement);
    act(() => vi.advanceTimersByTime(5000));
    expect(onClose).not.toHaveBeenCalled();

    fireEvent.mouseLeave(screen.getByText('Deleted').parentElement as HTMLElement);
    act(() => vi.advanceTimersByTime(1000));
    expect(onClose).toHaveBeenCalledWith('timeout');
  });

  it('keeps three at most, closing the oldest', () => {
    const oldest = vi.fn();
    show({ message: 'A', onClose: oldest });
    show({ message: 'B' });
    show({ message: 'C' });
    show({ message: 'D' });

    expect(oldest).toHaveBeenCalledWith('dismiss');
    expect(screen.queryByText('A')).not.toBeInTheDocument();
    expect(screen.getByText('D')).toBeInTheDocument();
  });

  it('announces errors as alerts', () => {
    show({ message: 'Could not delete', tone: 'error' });
    expect(screen.getByRole('alert')).toHaveTextContent('Could not delete');
  });
});
