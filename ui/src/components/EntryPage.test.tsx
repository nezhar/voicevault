import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { EntryPage } from './EntryPage';
import { LeaveGuard } from './TranscriptView';
import { ToastProvider } from './ui/Toast';
import { resetModelsCache } from '../hooks/useModels';
import { EntryPanel } from '../hooks/useRoute';
import { Entry } from '../types';

const api = vi.hoisted(() => ({
  getEntry: vi.fn(),
  setArchived: vi.fn(),
  moveToProject: vi.fn(),
  getAudioBlobUrl: vi.fn(),
  getTranscriptLines: vi.fn(),
  getPromptTemplates: vi.fn(),
  chatWithEntry: vi.fn(),
  generateSummary: vi.fn(),
  getAnnotations: vi.fn(),
  listModels: vi.fn(),
}));

vi.mock('../services/api', () => ({
  entryApi: {
    getEntry: api.getEntry,
    setArchived: api.setArchived,
    moveToProject: api.moveToProject,
    getAudioBlobUrl: api.getAudioBlobUrl,
    getTranscriptLines: api.getTranscriptLines,
    getPromptTemplates: api.getPromptTemplates,
    chatWithEntry: api.chatWithEntry,
    generateSummary: api.generateSummary,
    getAnnotations: api.getAnnotations,
  },
  modelApi: { list: api.listModels },
}));

const entry: Entry = {
  id: 'entry-1',
  title: 'Weekly sync',
  source_type: 'upload',
  filename: 'sync.mp3',
  status: 'READY',
  archived: false,
  has_audio: false,
  transcript: 'Hello there. We meet at noon.',
  transcript_segments: [
    { start: 0, end: 1, text: ' Hello there.' },
    { start: 1, end: 3, text: ' We meet at noon.' },
  ],
  owner: { id: 'me', display_name: 'Me' },
  created_at: '2026-12-01T10:00:00Z',
  updated_at: '2026-12-01T10:00:00Z',
};

const setWide = (wide: boolean) => {
  window.matchMedia = vi.fn().mockImplementation((query: string) => ({
    matches: wide,
    media: query,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }));
};

const renderPage = (
  props: Partial<React.ComponentProps<typeof EntryPage>> & { panel?: EntryPanel } = {},
) => {
  const leaveGuardRef: { current: LeaveGuard | null } = { current: null };
  const handlers = { onBack: vi.fn(), onDelete: vi.fn(), onEntryChanged: vi.fn() };
  render(
    <ToastProvider>
      <EntryPage
        entryId="entry-1"
        initialPanel={props.panel}
        projects={[]}
        currentUserId="me"
        backLabel="All entries"
        leaveGuardRef={leaveGuardRef}
        {...handlers}
        {...props}
      />
    </ToastProvider>,
  );
  return { ...handlers, leaveGuardRef };
};

const originalMatchMedia = window.matchMedia;

beforeEach(() => {
  resetModelsCache();
  Object.values(api).forEach((mock) => mock.mockReset());
  api.getEntry.mockResolvedValue(entry);
  api.getPromptTemplates.mockResolvedValue([]);
  api.getAnnotations.mockResolvedValue([]);
  api.listModels.mockResolvedValue({
    llm: { default: 'llama-small', options: [{ id: 'llama-small', label: 'Llama small' }] },
    asr: { default: null, options: [] },
  });
});

afterEach(() => {
  window.matchMedia = originalMatchMedia;
  vi.useRealTimers();
});

describe('EntryPage on a phone', () => {
  it('shows one tab at a time, the transcript first', async () => {
    renderPage();

    expect(await screen.findByRole('heading', { name: 'Weekly sync' })).toBeInTheDocument();
    const tabs = screen.getAllByRole('tab').map((tab) => tab.textContent);
    expect(tabs).toEqual(['Transcript', 'Chat', 'Summary', 'Details', 'History']);
    expect(screen.getByRole('tab', { name: 'Transcript' })).toHaveAttribute(
      'aria-selected',
      'true',
    );
    expect(screen.getByText('Hello there.')).toBeVisible();
    expect(screen.getByRole('tabpanel', { name: 'Transcript' })).toBeVisible();

    fireEvent.click(screen.getByRole('tab', { name: 'Details' }));
    expect(screen.getByRole('tabpanel', { name: 'Details' })).toBeVisible();
    expect(screen.queryByRole('tabpanel', { name: 'Transcript' })).not.toBeInTheDocument();
    expect(screen.getByText('Upload · sync.mp3')).toBeInTheDocument();
  });

  it('keeps the conversation while another tab is open', async () => {
    api.chatWithEntry.mockResolvedValue({
      message: 'Ana decided.',
      timestamp: '2026-12-26T10:00:00Z',
      model: 'llama-small',
    });
    renderPage({ panel: 'chat' });

    const chat = await screen.findByRole('tabpanel', { name: 'Chat' });
    fireEvent.change(within(chat).getByRole('textbox'), { target: { value: 'Who decided?' } });
    fireEvent.submit(within(chat).getByRole('textbox').closest('form')!);
    expect(await within(chat).findByText('Ana decided.')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('tab', { name: 'Summary' }));
    fireEvent.click(screen.getByRole('tab', { name: 'Chat' }));
    expect(screen.getByText('Ana decided.')).toBeVisible();
    expect(api.chatWithEntry).toHaveBeenCalledTimes(1);
  });

  it('moves between tabs with the arrow keys', async () => {
    renderPage();
    const transcriptTab = await screen.findByRole('tab', { name: 'Transcript' });

    fireEvent.keyDown(transcriptTab, { key: 'ArrowRight' });
    expect(screen.getByRole('tab', { name: 'Chat' })).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByRole('tab', { name: 'Chat' })).toHaveFocus();
    fireEvent.keyDown(screen.getByRole('tab', { name: 'Chat' }), { key: 'End' });
    expect(screen.getByRole('tab', { name: 'History' })).toHaveAttribute('aria-selected', 'true');
    fireEvent.keyDown(screen.getByRole('tab', { name: 'History' }), { key: 'ArrowRight' });
    expect(screen.getByRole('tab', { name: 'Transcript' })).toHaveAttribute(
      'aria-selected',
      'true',
    );
  });
});

describe('EntryPage on a wide screen', () => {
  beforeEach(() => setWide(true));

  it('keeps the transcript beside the tabs, which start at the chat', async () => {
    renderPage();

    expect(await screen.findByRole('region', { name: 'Transcript' })).toBeVisible();
    const tabs = screen.getAllByRole('tab').map((tab) => tab.textContent);
    expect(tabs).toEqual(['Chat', 'Summary', 'Details', 'History']);
    expect(screen.getByRole('tab', { name: 'Chat' })).toHaveAttribute('aria-selected', 'true');

    fireEvent.click(screen.getByRole('tab', { name: 'History' }));
    expect(screen.getByRole('region', { name: 'Transcript' })).toBeVisible();
    expect(await screen.findByText(/No edits yet/)).toBeVisible();
  });
});

describe('EntryPage loading', () => {
  it('says so when the entry is gone or out of reach', async () => {
    api.getEntry.mockRejectedValue(
      Object.assign(new Error('Not found'), { isAxiosError: true, response: { status: 404 } }),
    );
    const { onBack } = renderPage();

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'This entry does not exist, or you have no access to it.',
    );
    fireEvent.click(screen.getByRole('button', { name: 'Back to All entries' }));
    expect(onBack).toHaveBeenCalled();
  });

  it('reads a queued entry again until its transcript is there', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    api.getEntry
      .mockResolvedValueOnce({ ...entry, status: 'IN_PROGRESS', transcript: undefined })
      .mockResolvedValue(entry);
    const { onEntryChanged } = renderPage();

    const status = (await screen.findByText(/This page updates by itself\./)).closest('p');
    expect(status).toHaveTextContent('Transcribing, step 2 of 2. This page updates by itself.');
    expect(status).toBeVisible();
    await act(() => vi.advanceTimersByTimeAsync(5000));
    await waitFor(() => expect(screen.getByText('Hello there.')).toBeInTheDocument());
    expect(screen.queryByText(/This page updates by itself/)).not.toBeInTheDocument();
    expect(onEntryChanged).toHaveBeenLastCalledWith(expect.objectContaining({ status: 'READY' }));
  });
});

describe('EntryPage actions', () => {
  it('archives in place and undoes it from the toast', async () => {
    api.setArchived
      .mockResolvedValueOnce({ ...entry, archived: true })
      .mockResolvedValueOnce(entry);
    const { onEntryChanged } = renderPage();

    fireEvent.click(await screen.findByRole('button', { name: 'Archive' }));
    expect(await screen.findByText('Archived', { selector: 'span' })).toBeInTheDocument();
    expect(api.setArchived).toHaveBeenCalledWith('entry-1', true);
    expect(onEntryChanged).toHaveBeenLastCalledWith(expect.objectContaining({ archived: true }));

    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(api.setArchived).toHaveBeenLastCalledWith('entry-1', false));
    expect(await screen.findByRole('button', { name: 'Archive' })).toBeInTheDocument();
  });

  it('hands a deletion to the list, which offers the undo', async () => {
    const { onDelete } = renderPage();
    fireEvent.click(await screen.findByRole('button', { name: 'Delete' }));
    expect(onDelete).toHaveBeenCalledWith(expect.objectContaining({ id: 'entry-1' }));
  });

  it('offers only reading to someone who may not change the entry', async () => {
    api.getEntry.mockResolvedValue({ ...entry, owner: { id: 'other', display_name: 'Ana' } });
    renderPage();

    expect(await screen.findByText(/by Ana/)).toBeInTheDocument();
    for (const name of ['Edit details', 'Move', 'Archive', 'Delete']) {
      expect(screen.queryByRole('button', { name })).not.toBeInTheDocument();
    }
    expect(screen.getByRole('button', { name: 'Copy transcript' })).toBeInTheDocument();
  });

  it('stores a new summary and names its model', async () => {
    api.generateSummary.mockResolvedValue({
      summary: 'They meet at **noon**.',
      timestamp: '2026-12-26T10:00:00Z',
      model: 'llama-small',
    });
    const { onEntryChanged } = renderPage({ panel: 'summary' });

    const panel = await screen.findByRole('tabpanel', { name: 'Summary' });
    expect(within(panel).getByText('No summary yet.')).toBeInTheDocument();
    fireEvent.click(within(panel).getByRole('button', { name: 'Write a summary' }));

    expect(await within(panel).findByText('noon')).toBeInTheDocument();
    expect(within(panel).getByText('Written by Llama small')).toBeInTheDocument();
    expect(api.generateSummary).toHaveBeenCalledWith('entry-1', null);
    expect(onEntryChanged).toHaveBeenLastCalledWith(
      expect.objectContaining({ summary: 'They meet at **noon**.', summary_model: 'llama-small' }),
    );
  });
});
