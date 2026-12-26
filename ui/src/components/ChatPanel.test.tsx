import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import { ChatPanel } from './ChatPanel';
import { resetModelsCache } from '../hooks/useModels';
import { ModelsResponse } from '../types';

const { getPromptTemplates, chatWithEntry, listModels } = vi.hoisted(() => ({
  getPromptTemplates: vi.fn(),
  chatWithEntry: vi.fn(),
  listModels: vi.fn(),
}));

vi.mock('../services/api', () => ({
  entryApi: {
    getPromptTemplates,
    chatWithEntry,
  },
  modelApi: { list: listModels },
}));

const oneModel: ModelsResponse = {
  llm: { default: 'llama-small', options: [{ id: 'llama-small', label: 'llama-small' }] },
  asr: { default: null, options: [] },
};

const twoModels: ModelsResponse = {
  llm: {
    default: 'llama-small',
    options: [
      { id: 'llama-small', label: 'Llama small', description: 'Fast answers' },
      { id: 'llama-big', label: 'Llama big', description: 'Slower, more careful' },
    ],
  },
  asr: { default: null, options: [] },
};

beforeEach(() => {
  resetModelsCache();
  localStorage.clear();
  listModels.mockReset();
  listModels.mockResolvedValue(oneModel);
});

const readyEntry = {
  id: 'entry-1',
  title: 'Quarterly Review',
  source_type: 'upload' as const,
  status: 'READY' as const,
  archived: false,
  has_audio: false,
  transcript: 'Transcript content',
  created_at: '2026-04-03T10:00:00Z',
  updated_at: '2026-04-03T10:00:00Z',
};

describe('ChatPanel prompt templates', () => {
  beforeEach(() => {
    getPromptTemplates.mockResolvedValue([
      {
        id: 'template-1',
        label: 'Action items',
        preview_text: 'Extract decisions and owners',
        body_markdown: '## Action Items\n- List action items',
        sort_order: 10,
        is_active: true,
        created_at: '2026-04-03T00:00:00Z',
        updated_at: '2026-04-03T00:00:00Z',
      },
    ]);
    chatWithEntry.mockResolvedValue({
      message: 'Done',
      timestamp: '2026-04-03T10:00:00Z',
    });
  });

  it('supports preview, prefill, and immediate send for prompt templates', async () => {
    render(<ChatPanel entry={readyEntry} />);

    await waitFor(() => {
      expect(screen.getByText('Action items')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: 'Preview Action items' }));
    const preview = await screen.findByRole('dialog', { name: 'Action items' });
    expect(within(preview).getByText('Action Items')).toBeInTheDocument();
    // The preview is modal: the chat behind it is out of reach until it closes.
    expect(screen.queryByRole('button', { name: 'Use Only Action items' })).not.toBeInTheDocument();
    fireEvent.click(within(preview).getByRole('button', { name: 'Close preview' }));
    await waitFor(() =>
      expect(screen.queryByRole('dialog', { name: 'Action items' })).not.toBeInTheDocument(),
    );

    fireEvent.click(screen.getByRole('button', { name: 'Use Only Action items' }));
    await waitFor(() => {
      expect(screen.getByRole('textbox')).toHaveValue('## Action Items\n- List action items');
    });

    fireEvent.click(screen.getByRole('button', { name: 'Use & Send Action items' }));

    await waitFor(() => {
      expect(chatWithEntry).toHaveBeenCalledWith(
        'entry-1',
        expect.objectContaining({
          message: '## Action Items\n- List action items',
        }),
        expect.any(Function),
        expect.any(AbortSignal),
      );
    });
  });
});

describe('ChatPanel progress on long transcripts', () => {
  beforeEach(() => {
    getPromptTemplates.mockResolvedValue([]);
  });

  it('shows the sections being read, then the answer being written', async () => {
    let report: (progress: unknown) => void = () => undefined;
    let finish: (response: { message: string; timestamp: string }) => void = () => undefined;
    chatWithEntry.mockImplementation((_id, _data, onProgress) => {
      report = onProgress;
      return new Promise((resolve) => {
        finish = resolve;
      });
    });
    render(<ChatPanel entry={readyEntry} />);

    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'Who decided?' } });
    fireEvent.submit(screen.getByRole('textbox').closest('form')!);
    await waitFor(() => expect(chatWithEntry).toHaveBeenCalled());

    act(() => report({ type: 'progress', stage: 'map', done: 3, total: 12 }));
    expect(screen.getByRole('status')).toHaveTextContent('Reading the transcript: section 3 of 12');
    act(() => report({ type: 'progress', stage: 'reduce' }));
    expect(screen.getByRole('status')).toHaveTextContent('Writing the answer');

    await act(async () => finish({ message: 'Ana did.', timestamp: '2026-12-25T10:00:00Z' }));
    expect(screen.getByText('Ana did.')).toBeInTheDocument();
    expect(screen.queryByRole('status')).not.toBeInTheDocument();
  });

  it('says nothing extra for a transcript answered in one request', async () => {
    let report: (progress: unknown) => void = () => undefined;
    chatWithEntry.mockImplementation((_id, _data, onProgress) => {
      report = onProgress;
      return new Promise(() => undefined);
    });
    render(<ChatPanel entry={readyEntry} />);

    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'Summary?' } });
    fireEvent.submit(screen.getByRole('textbox').closest('form')!);
    await waitFor(() => expect(chatWithEntry).toHaveBeenCalled());

    act(() => report({ type: 'progress', stage: 'reduce' }));
    expect(screen.queryByRole('status')).not.toBeInTheDocument();
  });

  it('cancels a pending answer when the chat goes away', async () => {
    let signal: AbortSignal | undefined;
    chatWithEntry.mockImplementation((_id, _data, _onProgress, abortSignal) => {
      signal = abortSignal;
      return new Promise(() => undefined);
    });
    const { unmount } = render(<ChatPanel entry={readyEntry} />);

    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'Long one?' } });
    fireEvent.submit(screen.getByRole('textbox').closest('form')!);
    await waitFor(() => expect(signal).toBeDefined());

    unmount();
    expect(signal!.aborted).toBe(true);
  });
});

describe('ChatPanel model choice', () => {
  beforeEach(() => {
    getPromptTemplates.mockResolvedValue([]);
    chatWithEntry.mockReset();
    chatWithEntry.mockImplementation((_id, data) =>
      Promise.resolve({
        message: 'An answer',
        timestamp: '2026-12-26T10:00:00Z',
        model: data.model ?? 'llama-small',
      }),
    );
  });

  const ask = async (question: string) => {
    fireEvent.change(screen.getByRole('textbox'), { target: { value: question } });
    fireEvent.submit(screen.getByRole('textbox').closest('form')!);
    await screen.findByText('An answer');
  };

  it('offers no choice for a single model, but names it under the answer', async () => {
    render(<ChatPanel entry={readyEntry} />);
    await waitFor(() => expect(listModels).toHaveBeenCalled());
    expect(screen.queryByRole('combobox', { name: 'Model' })).not.toBeInTheDocument();

    await ask('Who decided?');
    expect(chatWithEntry.mock.calls[0][1].model).toBeUndefined();
    expect(screen.getByTitle('Model that wrote this answer')).toHaveTextContent('llama-small');
  });

  it('sends the picked model, names it under the answer and keeps it for next time', async () => {
    listModels.mockResolvedValue(twoModels);
    const { unmount } = render(<ChatPanel entry={readyEntry} />);

    const select = await screen.findByRole('combobox', { name: 'Model' });
    expect(select).toHaveValue('llama-small');
    expect(screen.getByRole('option', { name: 'Llama small (default)' })).toBeInTheDocument();
    fireEvent.change(select, { target: { value: 'llama-big' } });

    await ask('Who decided?');
    expect(chatWithEntry.mock.calls[0][1].model).toBe('llama-big');
    expect(screen.getByTitle('Model that wrote this answer')).toHaveTextContent('Llama big');

    unmount();
    render(<ChatPanel entry={readyEntry} />);
    expect(await screen.findByRole('combobox', { name: 'Model' })).toHaveValue('llama-big');
  });

  it('falls back to the default when the remembered model is no longer offered', async () => {
    localStorage.setItem('voicevault.model.llm', 'retired-model');
    listModels.mockResolvedValue(twoModels);
    render(<ChatPanel entry={readyEntry} />);

    expect(await screen.findByRole('combobox', { name: 'Model' })).toHaveValue('llama-small');
    await ask('Who decided?');
    expect(chatWithEntry.mock.calls[0][1].model).toBe('llama-small');
  });

  it('chats with the server default when the model list cannot be loaded', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => undefined);
    listModels.mockRejectedValue(new Error('offline'));
    render(<ChatPanel entry={readyEntry} />);
    await waitFor(() => expect(listModels).toHaveBeenCalled());

    await ask('Who decided?');
    expect(chatWithEntry.mock.calls[0][1].model).toBeUndefined();
    expect(screen.queryByRole('combobox', { name: 'Model' })).not.toBeInTheDocument();
  });
});

describe('ChatPanel beside an entry that changes', () => {
  beforeEach(() => {
    getPromptTemplates.mockResolvedValue([]);
    chatWithEntry.mockResolvedValue({ message: 'Ana decided.', timestamp: '2026-04-03T10:00:00Z' });
  });

  it('keeps the conversation through corrections and a new title, not for another entry', async () => {
    const { rerender } = render(<ChatPanel entry={readyEntry} />);
    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'Who decided?' } });
    fireEvent.submit(screen.getByRole('textbox').closest('form')!);
    await screen.findByText('Ana decided.');

    rerender(
      <ChatPanel
        entry={{ ...readyEntry, title: 'Q3 review', transcript: 'Corrected transcript content' }}
      />,
    );
    expect(screen.getByText('Ana decided.')).toBeInTheDocument();
    expect(screen.getByText('Who decided?')).toBeInTheDocument();

    rerender(<ChatPanel entry={{ ...readyEntry, id: 'entry-2', title: 'Kickoff' }} />);
    await waitFor(() => expect(screen.queryByText('Ana decided.')).not.toBeInTheDocument());
    expect(screen.getByText(/content from "Kickoff"/)).toBeInTheDocument();
  });
});
