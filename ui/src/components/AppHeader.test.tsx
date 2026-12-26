import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { User } from '../types';
import { AppHeader } from './AppHeader';

const user: User = {
  id: 'u1',
  email: 'ada@corp.com',
  display_name: 'Ada Lovelace',
  is_admin: false,
};

type Props = Partial<React.ComponentProps<typeof AppHeader>>;

const renderHeader = (props: Props = {}) => {
  const handlers = {
    onToggleSidebar: vi.fn(),
    onSearchChange: vi.fn().mockReturnValue(true),
    onOpenTokens: vi.fn(),
  };
  render(<AppHeader user={user} isSidebarOpen={false} searchQuery="" {...handlers} {...props} />);
  return handlers;
};

const openAccountMenu = () => {
  fireEvent.click(screen.getByRole('button', { name: 'Account: Ada Lovelace' }));
  return screen.getByRole('menu');
};

const search = () => screen.getByRole('searchbox', { name: 'Search entries' });

describe('AppHeader account menu', () => {
  it('names the user and offers only the tokens to a plain user without a login', () => {
    renderHeader();
    expect(screen.getByText('AL')).toBeInTheDocument();
    const menu = openAccountMenu();
    expect(within(menu).getByText('ada@corp.com')).toBeInTheDocument();
    expect(
      within(menu)
        .getAllByRole('menuitem')
        .map((item) => item.textContent),
    ).toEqual(['API tokens']);
  });

  it('adds admin, settings and log out when allowed, and runs them', () => {
    const onOpenAdmin = vi.fn();
    const onOpenSettings = vi.fn();
    const onLogout = vi.fn();
    const { onOpenTokens } = renderHeader({ onOpenAdmin, onOpenSettings, onLogout });

    const items = within(openAccountMenu()).getAllByRole('menuitem');
    expect(items.map((item) => item.textContent)).toEqual([
      'API tokens',
      'Admin',
      'Settings',
      'Log out',
    ]);

    const cases: [string, ReturnType<typeof vi.fn>][] = [
      ['API tokens', onOpenTokens],
      ['Admin', onOpenAdmin],
      ['Settings', onOpenSettings],
      ['Log out', onLogout],
    ];
    for (const [name, handler] of cases) {
      if (!screen.queryByRole('menu')) openAccountMenu();
      fireEvent.click(screen.getByRole('menuitem', { name }));
      expect(handler).toHaveBeenCalledTimes(1);
    }
  });

  it('shows the add button only when entries may be added', () => {
    const { unmount } = render(
      <AppHeader
        user={user}
        isSidebarOpen={false}
        onToggleSidebar={vi.fn()}
        searchQuery=""
        onSearchChange={vi.fn()}
        onOpenTokens={vi.fn()}
      />,
    );
    expect(screen.queryByRole('button', { name: 'New entry' })).not.toBeInTheDocument();
    unmount();

    const onAdd = vi.fn();
    renderHeader({ onAdd });
    fireEvent.click(screen.getByRole('button', { name: 'New entry' }));
    expect(onAdd).toHaveBeenCalled();
  });
});

describe('AppHeader search', () => {
  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('searches once typing pauses', async () => {
    const { onSearchChange } = renderHeader();
    fireEvent.change(search(), { target: { value: 'ro' } });
    fireEvent.change(search(), { target: { value: 'roadmap' } });
    expect(onSearchChange).not.toHaveBeenCalled();

    await act(() => vi.advanceTimersByTimeAsync(300));
    expect(onSearchChange).toHaveBeenCalledTimes(1);
    expect(onSearchChange).toHaveBeenCalledWith('roadmap');
  });

  it('shows the current search again when it was not applied', async () => {
    renderHeader({ onSearchChange: vi.fn().mockResolvedValue(false) });
    fireEvent.change(search(), { target: { value: 'roadmap' } });
    await act(() => vi.advanceTimersByTimeAsync(300));
    expect(search()).toHaveValue('');
  });

  it('goes to the search with / or Ctrl+K, but leaves / to text fields and dialogs', () => {
    renderHeader();
    const other = document.createElement('textarea');
    document.body.appendChild(other);

    fireEvent.keyDown(document.body, { key: '/' });
    expect(search()).toHaveFocus();

    other.focus();
    fireEvent.keyDown(other, { key: '/' });
    expect(other).toHaveFocus();
    fireEvent.keyDown(other, { key: 'k', ctrlKey: true });
    expect(search()).toHaveFocus();

    other.focus();
    const dialog = document.createElement('div');
    dialog.setAttribute('role', 'dialog');
    dialog.setAttribute('aria-modal', 'true');
    document.body.appendChild(dialog);
    fireEvent.keyDown(other, { key: 'k', metaKey: true });
    expect(other).toHaveFocus();

    dialog.remove();
    other.remove();
  });

  it('clears the search with Escape, then leaves it', async () => {
    const { onSearchChange } = renderHeader({ searchQuery: 'roadmap' });
    search().focus();
    fireEvent.keyDown(search(), { key: 'Escape' });
    expect(search()).toHaveValue('');
    await act(() => vi.advanceTimersByTimeAsync(0));
    expect(onSearchChange).toHaveBeenCalledWith('');

    fireEvent.keyDown(search(), { key: 'Escape' });
    expect(search()).not.toHaveFocus();
  });

  it('cancels a search on phones, dropping what was typed', async () => {
    const { onSearchChange } = renderHeader();
    fireEvent.click(screen.getByRole('button', { name: 'Search' }));
    fireEvent.change(search(), { target: { value: 'road' } });
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    await act(() => vi.advanceTimersByTimeAsync(300));

    expect(search()).toHaveValue('');
    expect(onSearchChange).not.toHaveBeenCalled();
  });
});
