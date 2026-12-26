import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { EntryMetadataModal } from './EntryMetadataModal';
import { resetModelsCache } from '../hooks/useModels';
import { Entry, ModelsResponse } from '../types';

const { updateMetadata, listModels } = vi.hoisted(() => ({
  updateMetadata: vi.fn(),
  listModels: vi.fn(),
}));

vi.mock('../services/api', () => ({
  entryApi: { updateMetadata },
  modelApi: { list: listModels },
}));

const entry: Entry = {
  id: 'entry-1',
  title: 'Board sync',
  source_type: 'upload',
  status: 'READY',
  archived: false,
  has_audio: true,
  transcript: 'Hello there.',
  asr_model: 'whisper-large-v3',
  transcription_provider: 'groq',
  transcription_model: 'whisper-large-v3',
  created_at: '2026-12-26T00:00:00Z',
  updated_at: '2026-12-26T00:00:00Z',
};

const asrChoice: ModelsResponse = {
  llm: { default: 'llama-small', options: [{ id: 'llama-small', label: 'llama-small' }] },
  asr: {
    default: 'whisper-large-v3-turbo',
    options: [
      { id: 'whisper-large-v3-turbo', label: 'Whisper turbo' },
      { id: 'whisper-large-v3', label: 'Whisper large', description: 'Slower, fewer mistakes' },
    ],
  },
};

const renderModal = (shown: Entry = entry) =>
  render(<EntryMetadataModal entry={shown} isOpen onClose={vi.fn()} onSaved={vi.fn()} />);

const save = () => fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));

describe('EntryMetadataModal transcription model', () => {
  beforeEach(() => {
    resetModelsCache();
    listModels.mockReset();
    listModels.mockResolvedValue(asrChoice);
    updateMetadata.mockReset();
    updateMetadata.mockResolvedValue(entry);
  });

  it('names the provider and model that wrote the current transcript', async () => {
    renderModal();
    expect(screen.getByText('Current transcript: Groq · whisper-large-v3')).toBeInTheDocument();
  });

  it('asks for a model only when the transcript is regenerated', async () => {
    renderModal();
    await waitFor(() => expect(listModels).toHaveBeenCalled());
    expect(screen.queryByLabelText('Transcription model')).not.toBeInTheDocument();

    save();
    await waitFor(() => expect(updateMetadata).toHaveBeenCalled());
    expect(updateMetadata.mock.calls[0][1].asr_model).toBeUndefined();
    expect(updateMetadata.mock.calls[0][1].regenerate_transcript).toBeUndefined();
  });

  it('regenerates with the model the entry asked for, or the one picked', async () => {
    renderModal();
    fireEvent.click(screen.getByRole('checkbox', { name: /Regenerate transcript on save/ }));

    const select = await screen.findByLabelText('Transcription model');
    expect(select).toHaveValue('whisper-large-v3');
    expect(select).toHaveAccessibleDescription('Slower, fewer mistakes');
    fireEvent.change(select, { target: { value: 'whisper-large-v3-turbo' } });

    save();
    await waitFor(() =>
      expect(updateMetadata).toHaveBeenCalledWith(
        'entry-1',
        expect.objectContaining({
          regenerate_transcript: true,
          asr_model: 'whisper-large-v3-turbo',
        }),
      ),
    );
  });

  it('shows and sends the default for a model that is no longer offered', async () => {
    renderModal({ ...entry, asr_model: 'retired-model' });
    fireEvent.click(screen.getByRole('checkbox', { name: /Regenerate transcript on save/ }));

    expect(await screen.findByLabelText('Transcription model')).toHaveValue(
      'whisper-large-v3-turbo',
    );
    save();
    await waitFor(() => expect(updateMetadata).toHaveBeenCalled());
    expect(updateMetadata.mock.calls[0][1]).toMatchObject({ regenerate_transcript: true });
    expect(updateMetadata.mock.calls[0][1].asr_model).toBeUndefined();
  });
});
