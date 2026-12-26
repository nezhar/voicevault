import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { Entry, TranscriptLine, TranscriptLines } from '../types';

const { getTranscriptLines, editTranscriptLine, getAudioBlobUrl } = vi.hoisted(() => ({
  getTranscriptLines: vi.fn(),
  editTranscriptLine: vi.fn(),
  getAudioBlobUrl: vi.fn(),
}));
vi.mock('../services/api', () => ({
  entryApi: { getTranscriptLines, editTranscriptLine, getAudioBlobUrl },
}));

import { TranscriptTimestampModal } from './TranscriptTimestampModal';

const entry: Entry = {
  id: 'entry-1',
  title: 'Weekly sync',
  source_type: 'upload',
  status: 'READY',
  archived: false,
  has_audio: false,
  transcript: 'Hello there. We meet at noon.',
  transcript_segments: [
    { start: 0, end: 1, text: ' Hello there.' },
    { start: 1, end: 3, text: ' We meet at noon.' },
  ],
  created_at: '2026-12-01T10:00:00Z',
  updated_at: '2026-12-01T10:00:00Z',
};

const line = (overrides: Partial<TranscriptLine>): TranscriptLine => ({
  index: 0,
  start: 0,
  end: 1,
  text: 'Hello there.',
  original_text: 'Hello there.',
  edited: false,
  edited_at: null,
  edited_by: null,
  ...overrides,
});

const timedLines: TranscriptLines = {
  timed: true,
  edited: false,
  lines: [
    line({}),
    line({
      index: 1,
      start: 1,
      end: 3,
      text: 'We meet at noon.',
      original_text: 'We meet at noon.',
    }),
  ],
};

const conflict = (detail: string) =>
  Object.assign(new Error(detail), {
    isAxiosError: true,
    response: { status: 409, data: { detail } },
  });

const renderModal = (props: Partial<React.ComponentProps<typeof TranscriptTimestampModal>> = {}) =>
  render(
    <TranscriptTimestampModal
      entry={entry}
      isOpen
      onClose={props.onClose ?? vi.fn()}
      canEdit
      startEditing
      {...props}
    />,
  );

beforeEach(() => {
  getTranscriptLines.mockReset();
  editTranscriptLine.mockReset();
  getAudioBlobUrl.mockReset();
});

describe('TranscriptTimestampModal editing', () => {
  it('saves a line on Enter, against the text it was loaded with', async () => {
    getTranscriptLines.mockResolvedValue(timedLines);
    editTranscriptLine.mockResolvedValue(
      line({
        index: 1,
        start: 1,
        end: 3,
        text: 'We meet at one.',
        original_text: 'We meet at noon.',
        edited: true,
        edited_by: 'Alice',
      }),
    );
    const onTranscriptChanged = vi.fn();
    renderModal({ onTranscriptChanged });

    const field = await screen.findByRole('textbox', { name: 'Transcript line at 00:01' });
    expect(screen.getByRole('button', { name: 'Jump to 00:01' })).toBeInTheDocument();
    fireEvent.focus(field);
    fireEvent.change(field, { target: { value: 'We meet at one.' } });
    fireEvent.keyDown(field, { key: 'Enter' });
    fireEvent.blur(field);

    await waitFor(() => expect(onTranscriptChanged).toHaveBeenCalledWith('entry-1'));
    expect(editTranscriptLine).toHaveBeenCalledWith(
      'entry-1',
      1,
      'We meet at one.',
      'We meet at noon.',
    );
    expect(field).toHaveValue('We meet at one.');
    expect(screen.getByText('Edited')).toHaveAttribute(
      'title',
      expect.stringContaining('Original: We meet at noon.'),
    );
  });

  it('undoes a draft on Escape without closing the dialog or saving', async () => {
    getTranscriptLines.mockResolvedValue(timedLines);
    const onClose = vi.fn();
    renderModal({ onClose });

    const field = await screen.findByRole('textbox', { name: 'Transcript line at 00:00' });
    fireEvent.focus(field);
    fireEvent.change(field, { target: { value: 'Typo' } });
    fireEvent.keyDown(field, { key: 'Escape' });
    fireEvent.blur(field);

    expect(field).toHaveValue('Hello there.');
    expect(editTranscriptLine).not.toHaveBeenCalled();
    expect(onClose).not.toHaveBeenCalled();
  });

  it('does not save a line that was left unchanged', async () => {
    getTranscriptLines.mockResolvedValue(timedLines);
    renderModal();

    const field = await screen.findByRole('textbox', { name: 'Transcript line at 00:00' });
    fireEvent.focus(field);
    fireEvent.blur(field);

    expect(editTranscriptLine).not.toHaveBeenCalled();
  });

  it('shows the other version when someone saved the line first, keeping the draft', async () => {
    getTranscriptLines.mockResolvedValueOnce(timedLines).mockResolvedValueOnce({
      ...timedLines,
      lines: [line({ text: 'Hi there.', edited: true }), timedLines.lines[1]],
    });
    editTranscriptLine.mockRejectedValue(conflict('This line was changed in the meantime'));
    const onTranscriptChanged = vi.fn();
    renderModal({ onTranscriptChanged });

    const field = await screen.findByRole('textbox', { name: 'Transcript line at 00:00' });
    fireEvent.change(field, { target: { value: 'Hello, there.' } });
    fireEvent.blur(field);

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Someone else changed this line to “Hi there.”',
    );
    expect(field).toHaveValue('Hello, there.');
    expect(getTranscriptLines).toHaveBeenCalledTimes(2);
    expect(onTranscriptChanged).not.toHaveBeenCalled();
  });

  it('reverts an edited line to its original text', async () => {
    getTranscriptLines.mockResolvedValue({
      timed: true,
      edited: true,
      lines: [line({ text: 'Hi there.', edited: true, edited_by: 'Bob' })],
    });
    editTranscriptLine.mockResolvedValue(line({}));
    renderModal();

    fireEvent.click(
      await screen.findByRole('button', { name: 'Revert line to the original text' }),
    );

    await waitFor(() =>
      expect(editTranscriptLine).toHaveBeenCalledWith('entry-1', 0, 'Hello there.', 'Hi there.'),
    );
    await waitFor(() =>
      expect(screen.getByRole('textbox', { name: 'Transcript line at 00:00' })).toHaveValue(
        'Hello there.',
      ),
    );
    expect(screen.queryByText('Edited')).not.toBeInTheDocument();
  });

  it('edits a pasted transcript as text, without times or a cursor', async () => {
    getTranscriptLines.mockResolvedValue({
      timed: false,
      edited: false,
      lines: [
        line({ start: null, end: null, text: 'First point.', original_text: 'First point.' }),
      ],
    });
    editTranscriptLine.mockResolvedValue(
      line({ start: null, end: null, text: 'First point,\nwith a remark.', edited: true }),
    );
    renderModal({
      entry: { ...entry, transcript: 'First point.', transcript_segments: undefined },
    });

    const field = await screen.findByRole('textbox', { name: 'Transcript line 1' });
    expect(screen.queryByRole('button', { name: /Jump to/ })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Auto-scroll/ })).not.toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Transcript' })).toBeInTheDocument();

    fireEvent.change(field, { target: { value: 'First point,\nwith a remark.' } });
    // Enter is a line break here; Ctrl+Enter saves.
    fireEvent.keyDown(field, { key: 'Enter' });
    expect(editTranscriptLine).not.toHaveBeenCalled();
    fireEvent.keyDown(field, { key: 'Enter', ctrlKey: true });
    fireEvent.blur(field);

    await waitFor(() =>
      expect(editTranscriptLine).toHaveBeenCalledWith(
        'entry-1',
        0,
        'First point,\nwith a remark.',
        'First point.',
      ),
    );
  });

  it('switches between reading and editing', async () => {
    getTranscriptLines.mockResolvedValue(timedLines);
    renderModal({ startEditing: false });

    expect(screen.queryByRole('textbox')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Edit transcript' }));
    expect(await screen.findAllByRole('textbox')).toHaveLength(2);

    fireEvent.click(screen.getByRole('button', { name: 'Done editing' }));
    await waitFor(() => expect(screen.queryByRole('textbox')).not.toBeInTheDocument());
    expect(screen.getByText('We meet at noon.')).toBeInTheDocument();

    // Editing again loads the lines afresh, with edits made by others meanwhile.
    fireEvent.click(screen.getByRole('button', { name: 'Edit transcript' }));
    expect(await screen.findAllByRole('textbox')).toHaveLength(2);
    expect(getTranscriptLines).toHaveBeenCalledTimes(2);
  });

  it('leaves edit mode only once a running save has finished', async () => {
    // Codex on #77: "Done editing" used to drop a save still in flight.
    getTranscriptLines.mockResolvedValue(timedLines);
    let finish: (value: TranscriptLine) => void = () => {};
    editTranscriptLine.mockReturnValue(
      new Promise<TranscriptLine>((resolve) => {
        finish = resolve;
      }),
    );
    renderModal();

    const field = await screen.findByRole('textbox', { name: 'Transcript line at 00:00' });
    fireEvent.change(field, { target: { value: 'Hi there.' } });
    fireEvent.blur(field);
    fireEvent.click(screen.getByRole('button', { name: 'Done editing' }));

    expect(screen.getAllByRole('textbox')).toHaveLength(2);
    finish(line({ text: 'Hi there.', edited: true }));
    await waitFor(() => expect(screen.queryByRole('textbox')).not.toBeInTheDocument());
  });

  it('keeps a failed change unless the user discards it', async () => {
    getTranscriptLines.mockResolvedValue(timedLines);
    editTranscriptLine.mockRejectedValue(new Error('offline'));
    const onClose = vi.fn();
    renderModal({ onClose });
    const answer = async (button: 'Cancel' | 'Discard') => {
      const question = await screen.findByRole('dialog', { name: 'Discard the unsaved line?' });
      fireEvent.click(within(question).getByRole('button', { name: button }));
      await waitFor(() =>
        expect(
          screen.queryByRole('dialog', { name: 'Discard the unsaved line?' }),
        ).not.toBeInTheDocument(),
      );
    };

    const field = await screen.findByRole('textbox', { name: 'Transcript line at 00:00' });
    fireEvent.change(field, { target: { value: 'Hi there.' } });
    fireEvent.blur(field);
    expect(await screen.findByRole('alert')).toHaveTextContent('This line could not be saved.');

    fireEvent.click(screen.getByRole('button', { name: 'Done editing' }));
    await answer('Cancel');
    expect(field).toHaveValue('Hi there.');

    // The footer button; the header's is named after the dialog.
    fireEvent.click(screen.getByRole('button', { name: 'Close' }));
    await answer('Cancel');
    expect(onClose).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name: 'Close' }));
    await answer('Discard');
    await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1));
  });

  it('offers no editing without the permission or a finished transcript', () => {
    const { unmount } = renderModal({ canEdit: false });
    expect(screen.queryByRole('button', { name: 'Edit transcript' })).not.toBeInTheDocument();
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument();
    unmount();

    renderModal({ entry: { ...entry, status: 'IN_PROGRESS' } });
    expect(screen.queryByRole('button', { name: 'Edit transcript' })).not.toBeInTheDocument();
    expect(getTranscriptLines).not.toHaveBeenCalled();
  });
});

describe('TranscriptTimestampModal header', () => {
  it('names the ASR provider and model that wrote the transcript', () => {
    renderModal({
      entry: { ...entry, transcription_provider: 'assemblyai', transcription_model: 'universal' },
      startEditing: false,
    });
    expect(screen.getByTitle('ASR provider and model of this transcript')).toHaveTextContent(
      'AssemblyAI · universal',
    );
  });

  it('says nothing about it for a transcript from before model tracking', () => {
    renderModal({ startEditing: false });
    expect(
      screen.queryByTitle('ASR provider and model of this transcript'),
    ).not.toBeInTheDocument();
  });
});
