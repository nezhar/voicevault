import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { DetailsPanel } from './DetailsPanel';
import { HistoryPanel } from './HistoryPanel';
import { SummaryPanel } from './SummaryPanel';
import { AuthContext, AuthState } from '../context/authContextValue';
import { resetModelsCache } from '../hooks/useModels';
import { Entry, TranscriptAnnotation } from '../types';

const api = vi.hoisted(() => ({
  getAnnotations: vi.fn(),
  generateSummary: vi.fn(),
  listModels: vi.fn(),
}));

vi.mock('../services/api', () => ({
  entryApi: { getAnnotations: api.getAnnotations, generateSummary: api.generateSummary },
  modelApi: { list: api.listModels },
}));

const entry: Entry = {
  id: 'entry-1',
  title: 'Weekly sync',
  source_type: 'upload',
  status: 'READY',
  archived: false,
  has_audio: true,
  transcript: 'Hello there. We meet at noon.',
  created_at: '2026-12-01T10:00:00Z',
  updated_at: '2026-12-02T10:00:00Z',
};

const annotation = (overrides: Partial<TranscriptAnnotation> = {}): TranscriptAnnotation => ({
  id: 'a1',
  line_index: 2,
  start: 75,
  end: 80,
  original_text: 'We meet at new.',
  previous_text: 'We meet at new.',
  text: 'We meet at noon.',
  active: true,
  created_at: new Date().toISOString(),
  author: { id: 'u1', display_name: 'Ana' },
  changes: [{ from: 'new', to: 'noon' }],
  ...overrides,
});

const twoModels = {
  llm: {
    default: 'small',
    options: [
      { id: 'small', label: 'Small model' },
      { id: 'large', label: 'Large model' },
    ],
  },
  asr: { default: null, options: [] },
};

beforeEach(() => {
  resetModelsCache();
  localStorage.clear();
  Object.values(api).forEach((mock) => mock.mockReset());
  api.listModels.mockResolvedValue(twoModels);
});

const row = (label: string) =>
  screen.getByText(label, { selector: 'dt' }).nextElementSibling as HTMLElement;

describe('DetailsPanel', () => {
  it('lists the source, settings, transcript and models', () => {
    render(
      <DetailsPanel
        entry={{
          ...entry,
          source_type: 'url',
          source_url: 'https://example.com/talk',
          project_id: 'p1',
          owner: { id: 'u1', display_name: 'Ana' },
          language: 'de',
          speakers: 'Ana, Ben',
          transcript_segments: [
            { start: 0, end: 1, text: 'Hello there.' },
            { start: 1, end: 2, text: 'We meet at noon.' },
          ],
          transcript_edited: true,
          transcription_provider: 'groq',
          transcription_model: 'whisper-large-v3-turbo',
          asr_model: 'whisper-large-v3',
        }}
        projects={[{ id: 'p1', name: 'Research' } as never]}
      />,
    );

    expect(within(row('Source')).getByRole('link')).toHaveAttribute(
      'href',
      'https://example.com/talk',
    );
    expect(row('Project')).toHaveTextContent('Research');
    expect(row('Owner')).toHaveTextContent('Ana');
    expect(row('Language')).toHaveTextContent('de');
    expect(row('Speakers')).toHaveTextContent('Ana, Ben');
    expect(row('Additional context')).toHaveTextContent('Not set');
    expect(row('Transcript')).toHaveTextContent('2 segments, with timestamps · edited by hand');
    expect(row('Transcribed with')).toHaveTextContent(
      'Groq · whisper-large-v3-turbo' + 'Requested: whisper-large-v3',
    );
    expect(screen.queryByRole('button', { name: 'Edit details' })).not.toBeInTheDocument();
  });

  it('names what is not set, and offers editing when allowed', () => {
    const onEdit = vi.fn();
    render(
      <DetailsPanel
        entry={{ ...entry, has_audio: false, transcript: undefined }}
        projects={[]}
        onEdit={onEdit}
      />,
    );

    expect(row('Source')).toHaveTextContent('Pasted transcript');
    expect(row('Project')).toHaveTextContent('Private');
    expect(row('Language')).toHaveTextContent('Detected automatically');
    expect(row('Transcript')).toHaveTextContent('None yet');
    expect(screen.queryByText('Transcribed with')).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Edit details' }));
    expect(onEdit).toHaveBeenCalled();
  });
});

describe('HistoryPanel', () => {
  it('shows each edit word by word, older transcripts marked', async () => {
    api.getAnnotations.mockResolvedValue([
      annotation(),
      annotation({
        id: 'a2',
        line_index: 0,
        start: null,
        active: false,
        author: null,
        previous_text: 'Helo',
        text: 'Hello',
        changes: [],
      }),
    ]);
    render(<HistoryPanel entryId="entry-1" version="v1" />);

    const list = await screen.findByRole('list', { name: 'Transcript edits, newest first' });
    const [first, second] = within(list).getAllByRole('listitem');
    expect(first).toHaveTextContent('Line 3');
    expect(first).toHaveTextContent('at 01:15');
    expect(first).toHaveTextContent('Ana');
    expect(within(first).getByLabelText('removed new')).toHaveTextContent('new');
    expect(within(first).getByLabelText('added noon')).toHaveTextContent('noon');
    expect(within(first).queryByText('Before retranscription')).not.toBeInTheDocument();

    expect(second).toHaveTextContent('Line 1');
    expect(second).not.toHaveTextContent(/at \d/);
    expect(within(second).getByText('Before retranscription')).toBeInTheDocument();
    expect(within(second).getByLabelText('removed Helo')).toBeInTheDocument();
    expect(within(second).getByLabelText('added Hello')).toBeInTheDocument();
  });

  it('reads the history again when the transcript changes', async () => {
    api.getAnnotations.mockResolvedValueOnce([]).mockResolvedValue([annotation()]);
    const { rerender } = render(<HistoryPanel entryId="entry-1" version="v1" />);
    expect(await screen.findByText(/No edits yet/)).toBeInTheDocument();

    rerender(<HistoryPanel entryId="entry-1" version="v2" />);
    expect(await screen.findByText('Line 3')).toBeInTheDocument();
    expect(api.getAnnotations).toHaveBeenCalledTimes(2);
  });

  it('offers a retry when loading fails', async () => {
    api.getAnnotations.mockRejectedValueOnce(new Error('offline')).mockResolvedValue([]);
    render(<HistoryPanel entryId="entry-1" version="v1" />);

    expect(await screen.findByText('The edit history could not be loaded.')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }));
    expect(await screen.findByText(/No edits yet/)).toBeInTheDocument();
  });
});

describe('SummaryPanel', () => {
  it('writes a summary with the chosen model', async () => {
    api.generateSummary.mockResolvedValue({ summary: 'Noon.', model: 'large' });
    const onSummarized = vi.fn();
    render(<SummaryPanel entry={entry} canEdit onSummarized={onSummarized} />);

    fireEvent.change(await screen.findByLabelText('Model'), { target: { value: 'large' } });
    fireEvent.click(screen.getByRole('button', { name: 'Write a summary' }));

    await waitFor(() => expect(onSummarized).toHaveBeenCalledWith('Noon.', 'large'));
    expect(api.generateSummary).toHaveBeenCalledWith('entry-1', 'large');
  });

  it('shows the stored summary and offers a new one', async () => {
    render(
      <SummaryPanel
        entry={{ ...entry, summary: 'They meet at noon.', summary_model: 'small' }}
        canEdit
        onSummarized={vi.fn()}
      />,
    );

    expect(screen.getByText('They meet at noon.')).toBeInTheDocument();
    expect(await screen.findByText('Written by Small model')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Write a new summary' })).toBeInTheDocument();
  });

  it('says why writing failed', async () => {
    api.generateSummary.mockRejectedValue(new Error('down'));
    const onSummarized = vi.fn();
    render(<SummaryPanel entry={entry} canEdit onSummarized={onSummarized} />);

    fireEvent.click(screen.getByRole('button', { name: 'Write a summary' }));
    expect(
      await screen.findByText('The summary could not be written. Please try again.'),
    ).toBeInTheDocument();
    expect(onSummarized).not.toHaveBeenCalled();
    expect(screen.getByRole('button', { name: 'Write a summary' })).toBeEnabled();
  });

  it('lets a viewer read the summary but not write one', async () => {
    render(
      <SummaryPanel
        entry={{ ...entry, summary: 'They meet at noon.', summary_model: 'small' }}
        canEdit={false}
        onSummarized={vi.fn()}
      />,
    );

    expect(screen.getByText('They meet at noon.')).toBeInTheDocument();
    expect(await screen.findByText('Written by Small model')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Write/ })).not.toBeInTheDocument();
    expect(screen.queryByLabelText('Model')).not.toBeInTheDocument();
  });

  it('waits for a transcript, and for the right to summarize', () => {
    const { unmount } = render(
      <SummaryPanel entry={{ ...entry, status: 'IN_PROGRESS' }} canEdit onSummarized={vi.fn()} />,
    );
    expect(
      screen.getByText('A summary can be written once the transcript is ready.'),
    ).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Write/ })).not.toBeInTheDocument();
    unmount();

    const auth = {
      user: {
        id: 'u1',
        email: 'reader@example.com',
        display_name: 'Reader',
        is_admin: false,
        capabilities: ['entries.view'],
      },
    } as unknown as AuthState;
    render(
      <AuthContext.Provider value={auth}>
        <SummaryPanel entry={entry} canEdit onSummarized={vi.fn()} />
      </AuthContext.Provider>,
    );
    expect(screen.getByText('No summary yet.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Write/ })).not.toBeInTheDocument();
  });
});
