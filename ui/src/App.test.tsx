import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import App from './App';
import { User } from './types';

const { getEntries, getPromptTemplates, getSystemPrompts, listProjects, authState } = vi.hoisted(
  () => ({
    getEntries: vi.fn(),
    getPromptTemplates: vi.fn(),
    getSystemPrompts: vi.fn(),
    listProjects: vi.fn(),
    authState: { user: null as User | null },
  }),
);

vi.mock('./services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('./services/api')>();
  return {
    ...actual,
    entryApi: { ...actual.entryApi, getEntries, getPromptTemplates, getSystemPrompts },
    projectApi: { ...actual.projectApi, list: listProjects },
  };
});

vi.mock('./context/AuthContext', () => ({
  useAuth: () => ({
    mode: 'oidc',
    user: authState.user,
    isLoading: false,
    isAuthenticated: authState.user !== null,
    loginWithToken: vi.fn(),
    logout: vi.fn(),
    refresh: vi.fn(),
  }),
}));

const member: User = {
  id: 'u1',
  email: 'bob@corp.com',
  display_name: 'Bob',
  is_admin: false,
};

const admin: User = { ...member, id: 'u2', email: 'ada@corp.com', is_admin: true };

// Opens the account menu in the header and finds its Settings item.
const settingsButton = () => {
  fireEvent.click(screen.getByRole('button', { name: /^Account/ }));
  return screen.queryByRole('menuitem', { name: 'Settings' });
};

describe('App settings for prompt templates and system prompts', () => {
  beforeEach(() => {
    getEntries.mockReset().mockResolvedValue({ entries: [], total: 0 });
    getPromptTemplates.mockReset().mockResolvedValue([]);
    getSystemPrompts.mockReset().mockResolvedValue([]);
    listProjects.mockReset().mockResolvedValue([]);
  });

  it('hides the settings from non-admins and fetches neither list', async () => {
    authState.user = member;

    render(<App />);
    await waitFor(() => expect(getEntries).toHaveBeenCalled());

    expect(settingsButton()).not.toBeInTheDocument();
    expect(getPromptTemplates).not.toHaveBeenCalled();
    expect(getSystemPrompts).not.toHaveBeenCalled();
  });

  it('offers the settings to admins, backed by the full template list and the system prompts', async () => {
    authState.user = admin;

    render(<App />);
    await waitFor(() => expect(getEntries).toHaveBeenCalled());

    expect(settingsButton()).toBeInTheDocument();
    expect(getPromptTemplates).toHaveBeenCalledWith(false);
    expect(getSystemPrompts).toHaveBeenCalled();
  });

  it('loads the settings dialog when it is first opened', async () => {
    authState.user = admin;

    render(<App />);
    await waitFor(() => expect(getEntries).toHaveBeenCalled());
    expect(screen.queryByRole('heading', { name: 'Settings' })).not.toBeInTheDocument();

    fireEvent.click(settingsButton()!);
    expect(await screen.findByRole('heading', { name: 'Settings' })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Close settings' }));
    expect(screen.queryByRole('heading', { name: 'Settings' })).not.toBeInTheDocument();
  });
});
