import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi, beforeEach } from 'vitest';

import { EntryForm } from './EntryForm';
import { resetModelsCache } from '../hooks/useModels';
import { ModelChoice, ModelsResponse } from '../types';

const { createFromTranscript, createFromUrl, uploadFile, listModels } = vi.hoisted(() => ({
  createFromTranscript: vi.fn(),
  createFromUrl: vi.fn(),
  uploadFile: vi.fn(),
  listModels: vi.fn(),
}));

vi.mock('../services/api', () => ({
  entryApi: {
    createFromTranscript,
    createFromUrl,
    uploadFile,
  },
  modelApi: { list: listModels },
}));

const withAsr = (asr: ModelChoice): ModelsResponse => ({
  llm: { default: 'llama-small', options: [{ id: 'llama-small', label: 'llama-small' }] },
  asr,
});

const createdEntry = {
  id: 'entry-1',
  title: 'Board sync',
  source_type: 'upload',
  status: 'NEW',
  archived: false,
  created_at: '2026-12-26T00:00:00Z',
  updated_at: '2026-12-26T00:00:00Z',
};

beforeEach(() => {
  resetModelsCache();
  localStorage.clear();
  listModels.mockReset();
  listModels.mockResolvedValue(withAsr({ default: null, options: [] }));
});

describe('EntryForm transcript submission', () => {
  beforeEach(() => {
    createFromTranscript.mockReset();
    createFromUrl.mockReset();
    uploadFile.mockReset();
  });

  it('creates an entry from an existing transcript', async () => {
    const onEntryCreated = vi.fn();
    const onClose = vi.fn();

    createFromTranscript.mockResolvedValue({
      id: 'entry-transcript-1',
      title: 'Board sync',
      source_type: 'upload',
      status: 'READY',
      archived: false,
      transcript: 'Already transcribed content',
      created_at: '2026-04-04T00:00:00Z',
      updated_at: '2026-04-04T00:00:00Z',
    });

    render(<EntryForm projects={[]} onEntryCreated={onEntryCreated} onClose={onClose} />);

    fireEvent.click(screen.getByLabelText('Transcript'));
    fireEvent.change(screen.getByLabelText('Title'), { target: { value: 'Board sync' } });
    fireEvent.change(screen.getByLabelText(/Transcript text/i), {
      target: { value: 'Already transcribed content' },
    });

    fireEvent.click(screen.getByRole('button', { name: 'Create Entry' }));

    await waitFor(() => {
      expect(createFromTranscript).toHaveBeenCalledWith({
        title: 'Board sync',
        transcript: 'Already transcribed content',
        language: undefined,
        project_id: null,
      });
    });

    expect(onEntryCreated).toHaveBeenCalledWith(
      expect.objectContaining({
        id: 'entry-transcript-1',
        status: 'READY',
      }),
    );
    expect(onClose).toHaveBeenCalled();
  });
});

describe('EntryForm transcription model', () => {
  beforeEach(() => {
    createFromUrl.mockReset();
    uploadFile.mockReset();
    createFromUrl.mockResolvedValue(createdEntry);
    uploadFile.mockResolvedValue(createdEntry);
  });

  // The dialog renders in a portal, outside the render container.
  const pickFile = () => {
    const input = document.querySelector<HTMLInputElement>('#file')!;
    const file = new File(['audio'], 'board-sync.mp3', { type: 'audio/mpeg' });
    fireEvent.change(input, { target: { files: [file] } });
  };

  it('offers no choice when the server has a single model', async () => {
    render(<EntryForm projects={[]} onEntryCreated={vi.fn()} onClose={vi.fn()} />);
    await waitFor(() => expect(listModels).toHaveBeenCalled());
    expect(screen.queryByLabelText('Transcription model')).not.toBeInTheDocument();

    pickFile();
    fireEvent.click(screen.getByRole('button', { name: 'Create Entry' }));
    await waitFor(() => expect(uploadFile).toHaveBeenCalled());
    expect(uploadFile.mock.calls[0][4]).toBeNull();
  });

  it('uploads with the picked model and keeps the pick for the next entry', async () => {
    listModels.mockResolvedValue(
      withAsr({
        default: null,
        options: [{ id: 'nova-3', label: 'Nova 3', description: 'Most accurate for English' }],
      }),
    );
    const { unmount } = render(
      <EntryForm projects={[]} onEntryCreated={vi.fn()} onClose={vi.fn()} />,
    );

    const select = await screen.findByLabelText('Transcription model');
    // Without ASR_MODEL the provider's own default is one of the choices.
    expect(select).toHaveValue('');
    expect(screen.getByRole('option', { name: 'Server default' })).toBeInTheDocument();
    fireEvent.change(select, { target: { value: 'nova-3' } });
    expect(select).toHaveAccessibleDescription('Most accurate for English');

    pickFile();
    fireEvent.click(screen.getByRole('button', { name: 'Create Entry' }));
    await waitFor(() => expect(uploadFile).toHaveBeenCalled());
    expect(uploadFile.mock.calls[0][4]).toBe('nova-3');

    unmount();
    render(<EntryForm projects={[]} onEntryCreated={vi.fn()} onClose={vi.fn()} />);
    expect(await screen.findByLabelText('Transcription model')).toHaveValue('nova-3');
  });

  it('sends the model with a URL and hides the choice for a pasted transcript', async () => {
    listModels.mockResolvedValue(
      withAsr({
        default: 'whisper-large-v3-turbo',
        options: [
          { id: 'whisper-large-v3-turbo', label: 'Whisper turbo' },
          { id: 'whisper-large-v3', label: 'Whisper large' },
        ],
      }),
    );
    render(<EntryForm projects={[]} onEntryCreated={vi.fn()} onClose={vi.fn()} />);

    const select = await screen.findByLabelText('Transcription model');
    expect(select).toHaveValue('whisper-large-v3-turbo');
    expect(screen.getByRole('option', { name: 'Whisper turbo (default)' })).toBeInTheDocument();
    expect(screen.queryByRole('option', { name: 'Server default' })).not.toBeInTheDocument();

    fireEvent.click(screen.getByLabelText('Transcript'));
    expect(screen.queryByLabelText('Transcription model')).not.toBeInTheDocument();

    fireEvent.click(screen.getByLabelText('From URL'));
    fireEvent.change(screen.getByLabelText('Transcription model'), {
      target: { value: 'whisper-large-v3' },
    });
    fireEvent.change(screen.getByLabelText(/^URL/), {
      target: { value: 'https://vimeo.com/123' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Create Entry' }));
    await waitFor(() =>
      expect(createFromUrl).toHaveBeenCalledWith(
        expect.objectContaining({
          source_url: 'https://vimeo.com/123',
          asr_model: 'whisper-large-v3',
        }),
      ),
    );
  });
});
