import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import App from './App';
import { Entry, User } from './types';

const {
  getEntries,
  getPromptTemplates,
  getSystemPrompts,
  listProjects,
  deleteEntry,
  deleteEntryOnUnload,
  setArchived,
  getEntry,
  listModels,
  createFromUrl,
} = vi.hoisted(() => ({
  getEntries: vi.fn(),
  getPromptTemplates: vi.fn(),
  getSystemPrompts: vi.fn(),
  listProjects: vi.fn(),
  deleteEntry: vi.fn(),
  deleteEntryOnUnload: vi.fn(),
  setArchived: vi.fn(),
  getEntry: vi.fn(),
  listModels: vi.fn(),
  createFromUrl: vi.fn(),
}));

vi.mock('./services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('./services/api')>();
  return {
    ...actual,
    entryApi: {
      ...actual.entryApi,
      getEntries,
      getPromptTemplates,
      getSystemPrompts,
      deleteEntry,
      deleteEntryOnUnload,
      setArchived,
      getEntry,
      createFromUrl,
    },
    projectApi: { ...actual.projectApi, list: listProjects },
    modelApi: { list: listModels },
  };
});

const user: User = { id: 'u1', email: 'bob@corp.com', display_name: 'Bob', is_admin: false };

vi.mock('./context/AuthContext', () => ({
  useAuth: () => ({
    mode: 'oidc',
    user,
    isLoading: false,
    isAuthenticated: true,
    loginWithToken: vi.fn(),
    logout: vi.fn(),
    refresh: vi.fn(),
  }),
}));

const makeEntry = (id: string, title: string, createdAt: string): Entry => ({
  id,
  title,
  source_type: 'upload',
  status: 'READY',
  transcript: 'Hello there.',
  created_at: createdAt,
  updated_at: createdAt,
  archived: false,
  has_audio: false,
  owner: { id: 'u1', display_name: 'Bob' },
});

const newer = makeEntry('e1', 'Weekly sync', '2026-04-03T10:00:00Z');
const older = makeEntry('e2', 'Kickoff', '2026-04-01T10:00:00Z');

const card = (title: string) => screen.queryByRole('heading', { name: title });
// Picks an action from the card's menu.
const cardAction = (title: string, action: string) => {
  fireEvent.click(screen.getByRole('button', { name: `Actions for ${title}` }));
  fireEvent.click(screen.getByRole('menuitem', { name: action }));
};

describe('deleting and archiving entries from their cards', () => {
  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    getEntries.mockReset().mockResolvedValue({ entries: [newer, older], total: 2 });
    getPromptTemplates.mockReset().mockResolvedValue([]);
    getSystemPrompts.mockReset().mockResolvedValue([]);
    listProjects.mockReset().mockResolvedValue([]);
    deleteEntry.mockReset().mockResolvedValue(undefined);
    deleteEntryOnUnload.mockReset();
    setArchived.mockReset();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('deletes without asking, and Undo brings the entry back without calling the API', async () => {
    render(<App />);
    await screen.findByRole('heading', { name: 'Weekly sync' });

    cardAction('Weekly sync', 'Delete');
    expect(card('Weekly sync')).not.toBeInTheDocument();
    expect(screen.getByText(/^1 entry$/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    expect(card('Weekly sync')).toBeInTheDocument();
    expect(screen.getByText(/^2 entries$/)).toBeInTheDocument();
    // Back in its place: still the newest.
    const headings = screen.getAllByRole('heading', { level: 3 }).map((h) => h.textContent);
    expect(headings).toEqual(['Weekly sync', 'Kickoff']);

    await act(() => vi.advanceTimersByTimeAsync(10000));
    expect(deleteEntry).not.toHaveBeenCalled();
  });

  it('deletes once the undo window has passed, and a refresh meanwhile keeps it hidden', async () => {
    render(<App />);
    await screen.findByRole('heading', { name: 'Weekly sync' });

    cardAction('Weekly sync', 'Delete');
    fireEvent.click(screen.getByRole('button', { name: 'Refresh' }));
    await waitFor(() => expect(getEntries).toHaveBeenCalledTimes(2));
    expect(card('Weekly sync')).not.toBeInTheDocument();
    expect(screen.getByText(/^1 entry$/)).toBeInTheDocument();
    expect(deleteEntry).not.toHaveBeenCalled();

    await act(() => vi.advanceTimersByTimeAsync(6000));
    expect(deleteEntry).toHaveBeenCalledWith('e1');
    expect(deleteEntry).toHaveBeenCalledTimes(1);
  });

  it('keeps the entry hidden while its deletion is on its way', async () => {
    let finishDelete = () => {};
    deleteEntry.mockImplementation(
      () => new Promise<void>((resolve) => (finishDelete = () => resolve())),
    );
    render(<App />);
    await screen.findByRole('heading', { name: 'Weekly sync' });

    cardAction('Weekly sync', 'Delete');
    await act(() => vi.advanceTimersByTimeAsync(6000));
    expect(deleteEntry).toHaveBeenCalledWith('e1');

    // A refresh meanwhile waits for the answer, then finds it gone.
    fireEvent.click(screen.getByRole('button', { name: 'Refresh' }));
    getEntries.mockResolvedValue({ entries: [older], total: 1 });
    expect(card('Weekly sync')).not.toBeInTheDocument();
    expect(getEntries).toHaveBeenCalledTimes(1);

    await act(async () => finishDelete());
    await waitFor(() => expect(getEntries).toHaveBeenCalledTimes(2));
    expect(card('Weekly sync')).not.toBeInTheDocument();
    expect(screen.getByText(/^1 entry$/)).toBeInTheDocument();
    expect(deleteEntry).toHaveBeenCalledTimes(1);
  });

  it('leaves a pending deletion out of the total when the next page loads', async () => {
    // 13 entries: page 1 holds the first 12, the one deleted among them.
    const all = Array.from({ length: 13 }, (_, index) =>
      makeEntry(
        `p${index}`,
        `Entry ${index}`,
        `2026-04-${String(20 - index).padStart(2, '0')}T10:00:00Z`,
      ),
    );
    getEntries.mockImplementation(async (page: number) => ({
      entries: all.slice((page - 1) * 12, page * 12),
      total: 13,
    }));
    render(<App />);
    await screen.findByRole('heading', { name: 'Entry 0' });

    cardAction('Entry 0', 'Delete');
    expect(screen.getByText(/Showing 11 of 12/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Load more' }));

    await screen.findByRole('heading', { name: 'Entry 12' });
    expect(screen.getByText(/^12 entries$/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Load more' })).not.toBeInTheDocument();
  });

  it('does not show an entry twice when Undo put it back before the next page', async () => {
    const all = Array.from({ length: 25 }, (_, index) =>
      makeEntry(
        `p${index}`,
        `Entry ${index}`,
        new Date(Date.UTC(2026, 3, 30 - index, 10)).toISOString(),
      ),
    );
    const archivedIds = new Set<string>();
    getEntries.mockImplementation(
      async (page: number, perPage: number, _search?: string, archived = false) => {
        const list = all.filter((entry) => archivedIds.has(entry.id) === archived);
        return { entries: list.slice((page - 1) * perPage, page * perPage), total: list.length };
      },
    );
    setArchived.mockImplementation(async (id: string, archived: boolean) => {
      if (archived) archivedIds.add(id);
      else archivedIds.delete(id);
      return { ...all.find((entry) => entry.id === id)!, archived };
    });
    render(<App />);
    await screen.findByRole('heading', { name: 'Entry 0' });

    cardAction('Entry 0', 'Archive');
    await waitFor(() => expect(card('Entry 0')).not.toBeInTheDocument());
    fireEvent.click(screen.getByRole('button', { name: 'Refresh' }));
    await screen.findByRole('heading', { name: 'Entry 12' });
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    await screen.findByRole('heading', { name: 'Entry 0' });
    expect(screen.getByText(/Showing 13 of 25/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Load more' }));
    await screen.findByRole('heading', { name: 'Entry 23' });
    expect(screen.getAllByRole('heading', { name: 'Entry 12' })).toHaveLength(1);
    expect(screen.getByText(/Showing 24 of 25/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Load more' }));
    await screen.findByRole('heading', { name: 'Entry 24' });
    expect(screen.getByText(/^25 entries$/)).toBeInTheDocument();
  });

  it('reads the total only once a deletion on its way has settled', async () => {
    let all = Array.from({ length: 14 }, (_, index) =>
      makeEntry(
        `p${index}`,
        `Entry ${index}`,
        new Date(Date.UTC(2026, 3, 30 - index, 10)).toISOString(),
      ),
    );
    getEntries.mockImplementation(async (page: number, perPage: number) => ({
      entries: all.slice((page - 1) * perPage, page * perPage),
      total: all.length,
    }));
    let finishDelete = () => {};
    deleteEntry.mockImplementation((id: string) => {
      // The server has removed it before its answer reaches the browser.
      all = all.filter((entry) => entry.id !== id);
      return new Promise<void>((resolve) => (finishDelete = () => resolve()));
    });
    render(<App />);
    await screen.findByRole('heading', { name: 'Entry 0' });

    cardAction('Entry 0', 'Delete');
    await act(() => vi.advanceTimersByTimeAsync(6000));
    expect(deleteEntry).toHaveBeenCalledWith('p0');
    fireEvent.click(screen.getByRole('button', { name: 'Refresh' }));
    await act(() => vi.advanceTimersByTimeAsync(100));
    expect(getEntries).toHaveBeenCalledTimes(1);

    await act(async () => finishDelete());
    await screen.findByRole('heading', { name: 'Entry 12' });
    expect(screen.getByText(/Showing 12 of 13/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Load more' })).toBeInTheDocument();
  });

  it('sends a pending deletion when the page goes away', async () => {
    render(<App />);
    await screen.findByRole('heading', { name: 'Weekly sync' });

    cardAction('Weekly sync', 'Delete');
    window.dispatchEvent(new Event('pagehide'));
    expect(deleteEntryOnUnload).toHaveBeenCalledWith('e1');

    // The toast running out afterwards does not delete a second time.
    await act(() => vi.advanceTimersByTimeAsync(6000));
    expect(deleteEntry).not.toHaveBeenCalled();
  });

  it('puts the entry back and says so when the deletion fails', async () => {
    deleteEntry.mockRejectedValue(new Error('offline'));
    render(<App />);
    await screen.findByRole('heading', { name: 'Weekly sync' });

    cardAction('Weekly sync', 'Delete');
    await act(() => vi.advanceTimersByTimeAsync(6000));

    expect(await screen.findByRole('alert')).toHaveTextContent('Could not delete “Weekly sync”');
    expect(card('Weekly sync')).toBeInTheDocument();
  });

  it('archives without asking and undoes it from the toast', async () => {
    setArchived.mockImplementation(async (_id: string, archived: boolean) => ({
      ...newer,
      archived,
    }));
    render(<App />);
    await screen.findByRole('heading', { name: 'Weekly sync' });

    cardAction('Weekly sync', 'Archive');
    await waitFor(() => expect(card('Weekly sync')).not.toBeInTheDocument());
    expect(setArchived).toHaveBeenCalledWith('e1', true);

    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(card('Weekly sync')).toBeInTheDocument());
    expect(setArchived).toHaveBeenLastCalledWith('e1', false);
    expect(screen.getByText(/^2 entries$/)).toBeInTheDocument();
  });

  describe('after the user has moved to another list', () => {
    // Search results: 30 entries, 12 per page, none of them the cards above.
    const searchPage = (page: number) =>
      Array.from({ length: 12 }, (_, index) =>
        makeEntry(`s${page}-${index}`, `Result ${page}.${index}`, '2026-03-01T10:00:00Z'),
      );

    beforeEach(() => {
      getEntries.mockImplementation(async (page: number, _perPage: number, search?: string) =>
        search ? { entries: searchPage(page), total: 30 } : { entries: [newer, older], total: 2 },
      );
    });

    const searchFor = async (query: string) => {
      fireEvent.change(screen.getByRole('searchbox', { name: 'Search entries' }), {
        target: { value: query },
      });
      await screen.findByRole('heading', { name: 'Result 1.0' });
    };

    it('reloads that list when a deletion fails, instead of adding the entry to it', async () => {
      deleteEntry.mockRejectedValue(new Error('offline'));
      render(<App />);
      await screen.findByRole('heading', { name: 'Weekly sync' });

      cardAction('Weekly sync', 'Delete');
      await searchFor('result');
      const calls = getEntries.mock.calls.length;
      await act(() => vi.advanceTimersByTimeAsync(6000));

      expect(await screen.findByRole('alert')).toHaveTextContent('Could not delete “Weekly sync”');
      await waitFor(() => expect(getEntries).toHaveBeenCalledTimes(calls + 1));
      expect(getEntries).toHaveBeenLastCalledWith(1, 12, 'result', false, undefined, false);
      expect(card('Weekly sync')).not.toBeInTheDocument();
      expect(screen.getByText(/Showing 12 of 30/)).toBeInTheDocument();
    });

    it('reloads that list when an archive is undone, instead of adding the entry to it', async () => {
      setArchived.mockImplementation(async (_id: string, archived: boolean) => ({
        ...newer,
        archived,
      }));
      render(<App />);
      await screen.findByRole('heading', { name: 'Weekly sync' });

      cardAction('Weekly sync', 'Archive');
      await waitFor(() => expect(card('Weekly sync')).not.toBeInTheDocument());
      await searchFor('result');
      const calls = getEntries.mock.calls.length;

      fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
      await waitFor(() => expect(setArchived).toHaveBeenLastCalledWith('e1', false));
      await waitFor(() => expect(getEntries).toHaveBeenCalledTimes(calls + 1));
      expect(card('Weekly sync')).not.toBeInTheDocument();
      expect(screen.getByText(/Showing 12 of 30/)).toBeInTheDocument();
    });

    it('starts the pages over when an undo reloads the list', async () => {
      render(<App />);
      await screen.findByRole('heading', { name: 'Weekly sync' });

      cardAction('Weekly sync', 'Delete');
      await searchFor('result');
      fireEvent.click(screen.getByRole('button', { name: 'Load more' }));
      await screen.findByRole('heading', { name: 'Result 2.0' });

      fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
      await waitFor(() => expect(screen.queryByText('Result 2.0')).not.toBeInTheDocument());
      fireEvent.click(screen.getByRole('button', { name: 'Load more' }));

      await screen.findByRole('heading', { name: 'Result 2.0' });
      expect(getEntries).toHaveBeenLastCalledWith(2, 12, 'result', false, undefined, false);
    });
  });
});

describe('the entry page', () => {
  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    getEntries.mockReset().mockResolvedValue({ entries: [newer, older], total: 2 });
    getEntry.mockReset().mockResolvedValue(newer);
    getPromptTemplates.mockReset().mockResolvedValue([]);
    getSystemPrompts.mockReset().mockResolvedValue([]);
    listProjects.mockReset().mockResolvedValue([]);
    listModels.mockReset().mockResolvedValue({
      llm: { default: 'small', options: [{ id: 'small', label: 'Small' }] },
      asr: { default: null, options: [] },
    });
    deleteEntry.mockReset().mockResolvedValue(undefined);
  });

  afterEach(() => {
    vi.useRealTimers();
    window.history.replaceState(null, '', '/');
  });

  const openEntry = async () => {
    render(<App />);
    fireEvent.click(await screen.findByRole('link', { name: 'Weekly sync' }));
    await screen.findByRole('heading', { level: 1, name: 'Weekly sync' });
  };

  it('opens from its card at its own address, and the back button keeps the list', async () => {
    await openEntry();
    expect(window.location.pathname).toBe('/entries/e1');
    expect(getEntry).toHaveBeenCalledWith('e1');
    expect(card('Kickoff')).not.toBeInTheDocument();
    const calls = getEntries.mock.calls.length;

    fireEvent.click(screen.getByRole('button', { name: 'Back to All entries' }));
    expect(await screen.findByRole('heading', { name: 'Kickoff' })).toBeInTheDocument();
    expect(window.location.pathname).toBe('/');
    // Shown at once from what was loaded, then read again quietly.
    await waitFor(() => expect(getEntries).toHaveBeenCalledTimes(calls + 1));
    expect(screen.getByText(/^2 entries$/)).toBeInTheDocument();
  });

  it('searches from the page: back to the list it came from, with the results', async () => {
    getEntries.mockImplementation(async (_page: number, _perPage: number, search?: string) =>
      search
        ? { entries: [makeEntry('r1', 'Found it', '2026-03-01T10:00:00Z')], total: 1 }
        : { entries: [newer, older], total: 2 },
    );
    await openEntry();
    const scrollTo = vi.spyOn(window, 'scrollTo');
    const calls = getEntries.mock.calls.length;

    fireEvent.change(screen.getByRole('searchbox', { name: 'Search entries' }), {
      target: { value: 'found' },
    });
    expect(await screen.findByRole('heading', { name: 'Found it' })).toBeInTheDocument();
    expect(window.location.pathname).toBe('/');
    expect(screen.getByText('1 result for “found”')).toBeInTheDocument();
    // Straight to the results, from the top: the list as it was left is not read again.
    expect(getEntries.mock.calls.slice(calls)).toEqual([[1, 12, 'found', false, undefined, false]]);
    expect(scrollTo).toHaveBeenCalledWith(0, 0);
    scrollTo.mockRestore();
  });

  it('adds an entry from the page to the list it came from, and offers to open it', async () => {
    const added = makeEntry('e9', 'Fresh import', '2026-04-05T10:00:00Z');
    createFromUrl.mockReset().mockResolvedValue(added);
    await openEntry();

    fireEvent.click(screen.getByRole('button', { name: 'New entry' }));
    fireEvent.click(await screen.findByLabelText('From URL'));
    fireEvent.change(screen.getByLabelText(/^URL/), {
      target: { value: 'https://example.com/talk.mp3' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Create Entry' }));

    expect((await screen.findByText('“Fresh import”')).parentElement).toHaveTextContent(
      'Added “Fresh import”',
    );
    expect(screen.getByRole('button', { name: 'Open' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { level: 1, name: 'Weekly sync' })).toBeInTheDocument();

    // The server has it now too, for the quiet refresh on the way back.
    getEntries.mockResolvedValue({ entries: [added, newer, older], total: 3 });
    fireEvent.click(screen.getByRole('button', { name: 'Back to All entries' }));
    // Shown at once, from the list kept while the page was open.
    expect(screen.getByRole('heading', { name: 'Fresh import' })).toBeInTheDocument();
    expect(screen.getByText(/^3 entries$/)).toBeInTheDocument();
  });

  it('goes back to the list on delete, where Undo is offered', async () => {
    await openEntry();
    fireEvent.click(screen.getByRole('button', { name: 'Delete' }));

    expect(await screen.findByRole('heading', { name: 'Kickoff' })).toBeInTheDocument();
    expect(card('Weekly sync')).not.toBeInTheDocument();
    expect(window.location.pathname).toBe('/');
    expect(screen.getByRole('button', { name: 'Undo' })).toBeInTheDocument();

    await act(() => vi.advanceTimersByTimeAsync(6000));
    expect(deleteEntry).toHaveBeenCalledWith('e1');
    expect(card('Weekly sync')).not.toBeInTheDocument();
  });

  it('puts an entry archived on its page back in the list when that is undone', async () => {
    // Two pages are loaded, so the way back shows the list as it was, without a reload.
    const pageOne = [
      newer,
      ...Array.from({ length: 11 }, (_, index) =>
        makeEntry(`p1-${index}`, `Entry 1.${index}`, `2026-03-${10 + index}T10:00:00Z`),
      ),
    ];
    const pageTwo = [makeEntry('p2-0', 'Entry 2.0', '2026-02-01T10:00:00Z')];
    getEntries.mockImplementation(async (page: number) => ({
      entries: page === 1 ? pageOne : pageTwo,
      total: 13,
    }));
    setArchived.mockReset().mockImplementation(async (_id: string, archived: boolean) => ({
      ...newer,
      archived,
    }));
    render(<App />);
    fireEvent.click(await screen.findByRole('button', { name: 'Load more' }));
    await screen.findByRole('heading', { name: 'Entry 2.0' });

    fireEvent.click(screen.getByRole('link', { name: 'Weekly sync' }));
    await screen.findByRole('heading', { level: 1, name: 'Weekly sync' });
    fireEvent.click(screen.getByRole('button', { name: 'Archive' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(setArchived).toHaveBeenLastCalledWith('e1', false));
    await screen.findByRole('button', { name: 'Archive' });
    const calls = getEntries.mock.calls.length;

    fireEvent.click(screen.getByRole('button', { name: 'Back to All entries' }));
    expect(await screen.findByRole('heading', { name: 'Weekly sync' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Entry 2.0' })).toBeInTheDocument();
    expect(screen.getByText(/^13 entries$/)).toBeInTheDocument();
    expect(getEntries).toHaveBeenCalledTimes(calls);
    const headings = screen.getAllByRole('heading', { level: 3 }).map((h) => h.textContent);
    expect(headings[0]).toBe('Weekly sync');
  });

  it('puts the entry back when the Undo is clicked after going back to the list', async () => {
    const pageOne = [
      newer,
      ...Array.from({ length: 11 }, (_, index) =>
        makeEntry(`p1-${index}`, `Entry 1.${index}`, `2026-03-${10 + index}T10:00:00Z`),
      ),
    ];
    const pageTwo = [makeEntry('p2-0', 'Entry 2.0', '2026-02-01T10:00:00Z')];
    getEntries.mockImplementation(async (page: number) => ({
      entries: page === 1 ? pageOne : pageTwo,
      total: 13,
    }));
    setArchived.mockReset().mockImplementation(async (_id: string, archived: boolean) => ({
      ...newer,
      archived,
    }));
    render(<App />);
    fireEvent.click(await screen.findByRole('button', { name: 'Load more' }));
    await screen.findByRole('heading', { name: 'Entry 2.0' });

    fireEvent.click(screen.getByRole('link', { name: 'Weekly sync' }));
    await screen.findByRole('heading', { level: 1, name: 'Weekly sync' });
    fireEvent.click(screen.getByRole('button', { name: 'Archive' }));
    const undo = await screen.findByRole('button', { name: 'Undo' });

    fireEvent.click(screen.getByRole('button', { name: 'Back to All entries' }));
    await screen.findByRole('heading', { name: 'Entry 2.0' });
    expect(card('Weekly sync')).not.toBeInTheDocument();
    expect(screen.getByText(/^12 entries$/)).toBeInTheDocument();

    fireEvent.click(undo);
    await waitFor(() => expect(setArchived).toHaveBeenLastCalledWith('e1', false));
    expect(await screen.findByRole('heading', { name: 'Weekly sync' })).toBeInTheDocument();
    expect(screen.getByText(/^13 entries$/)).toBeInTheDocument();
  });
});
