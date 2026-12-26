import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { AxiosError, AxiosHeaders } from 'axios';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { SystemPromptSettings } from './SystemPromptSettings';

const mockPrompts = [
  {
    task: 'chat' as const,
    body: 'You are a chat assistant.',
    updated_at: '2026-04-09T00:00:00Z',
  },
  {
    task: 'summary' as const,
    body: 'You are a summary assistant.',
    updated_at: '2026-04-09T00:00:00Z',
  },
];

describe('SystemPromptSettings', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('renders both task cards', () => {
    render(
      <SystemPromptSettings
        prompts={mockPrompts}
        isLoading={false}
        error={null}
        onUpdate={vi.fn()}
        onReset={vi.fn()}
      />,
    );

    expect(screen.getByText('Chat')).toBeInTheDocument();
    expect(screen.getByText('Summary')).toBeInTheDocument();
  });

  it('shows current body in each textarea', () => {
    render(
      <SystemPromptSettings
        prompts={mockPrompts}
        isLoading={false}
        error={null}
        onUpdate={vi.fn()}
        onReset={vi.fn()}
      />,
    );

    const textareas = screen.getAllByRole('textbox');
    expect(textareas[0]).toHaveValue('You are a chat assistant.');
    expect(textareas[1]).toHaveValue('You are a summary assistant.');
  });

  it('marks card dirty when body is edited', () => {
    render(
      <SystemPromptSettings
        prompts={mockPrompts}
        isLoading={false}
        error={null}
        onUpdate={vi.fn()}
        onReset={vi.fn()}
      />,
    );

    const textareas = screen.getAllByRole('textbox');
    fireEvent.change(textareas[0], { target: { value: 'edited chat prompt' } });

    const saveButtons = screen.getAllByRole('button', { name: /save/i });
    expect(saveButtons[0]).not.toBeDisabled();
  });

  it('calls onUpdate with task and new body when Save is clicked', async () => {
    const onUpdate = vi.fn().mockResolvedValue(undefined);

    render(
      <SystemPromptSettings
        prompts={mockPrompts}
        isLoading={false}
        error={null}
        onUpdate={onUpdate}
        onReset={vi.fn()}
      />,
    );

    const textareas = screen.getAllByRole('textbox');
    fireEvent.change(textareas[0], { target: { value: 'new chat body' } });

    const saveButtons = screen.getAllByRole('button', { name: /save/i });
    fireEvent.click(saveButtons[0]);

    await waitFor(() => {
      expect(onUpdate).toHaveBeenCalledWith('chat', 'new chat body');
    });
  });

  it('does not let a blank prompt be saved', () => {
    const onUpdate = vi.fn();

    render(
      <SystemPromptSettings
        prompts={mockPrompts}
        isLoading={false}
        error={null}
        onUpdate={onUpdate}
        onReset={vi.fn()}
      />,
    );

    fireEvent.change(screen.getAllByRole('textbox')[0], { target: { value: '  \n' } });

    const saveButton = screen.getAllByRole('button', { name: /save/i })[0];
    expect(saveButton).toBeDisabled();
    expect(screen.getByText(/cannot be empty/)).toBeInTheDocument();
    fireEvent.click(saveButton);
    expect(onUpdate).not.toHaveBeenCalled();
  });

  it('shows why the API refused a prompt', async () => {
    const detail = 'The chat prompt must contain {transcript}.';
    const onUpdate = vi.fn().mockRejectedValue(
      new AxiosError('Unprocessable', 'ERR_BAD_REQUEST', undefined, undefined, {
        data: { detail },
        status: 422,
        statusText: 'Unprocessable Entity',
        headers: {},
        config: { headers: new AxiosHeaders() },
      }),
    );

    render(
      <SystemPromptSettings
        prompts={mockPrompts}
        isLoading={false}
        error={null}
        onUpdate={onUpdate}
        onReset={vi.fn()}
      />,
    );

    fireEvent.change(screen.getAllByRole('textbox')[0], { target: { value: 'No transcript' } });
    fireEvent.click(screen.getAllByRole('button', { name: /save/i })[0]);

    expect(await screen.findByText(detail)).toBeInTheDocument();
    expect(screen.getAllByRole('textbox')[0]).toHaveValue('No transcript');
  });

  it('locks the prompt while its save is pending', async () => {
    let finishSave: () => void = () => {};
    const onUpdate = vi.fn(
      () =>
        new Promise<void>((resolve) => {
          finishSave = resolve;
        }),
    );

    render(
      <SystemPromptSettings
        prompts={mockPrompts}
        isLoading={false}
        error={null}
        onUpdate={onUpdate}
        onReset={vi.fn()}
      />,
    );

    fireEvent.change(screen.getAllByRole('textbox')[0], { target: { value: 'saving this' } });
    fireEvent.click(screen.getAllByRole('button', { name: /save/i })[0]);

    await waitFor(() => expect(screen.getAllByRole('textbox')[0]).toBeDisabled());
    expect(screen.getAllByRole('textbox')[1]).not.toBeDisabled();

    finishSave();
    await waitFor(() => expect(screen.getAllByRole('textbox')[0]).not.toBeDisabled());
  });

  it('calls onReset when Reset is confirmed', async () => {
    const onReset = vi.fn().mockResolvedValue(undefined);

    render(
      <SystemPromptSettings
        prompts={mockPrompts}
        isLoading={false}
        error={null}
        onUpdate={vi.fn()}
        onReset={onReset}
      />,
    );

    fireEvent.click(screen.getAllByRole('button', { name: 'Reset to default' })[0]);
    const dialog = await screen.findByRole('dialog', { name: 'Reset to the default prompt?' });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Reset' }));

    await waitFor(() => {
      expect(onReset).toHaveBeenCalledWith('chat');
    });
  });

  it('keeps the edits and shows an error when a reset fails', async () => {
    const onReset = vi.fn().mockRejectedValue(new Error('network down'));

    render(
      <SystemPromptSettings
        prompts={mockPrompts}
        isLoading={false}
        error={null}
        onUpdate={vi.fn()}
        onReset={onReset}
      />,
    );

    fireEvent.change(screen.getAllByRole('textbox')[0], { target: { value: 'my edit' } });
    fireEvent.click(screen.getAllByRole('button', { name: 'Reset to default' })[0]);
    fireEvent.click(
      within(await screen.findByRole('dialog')).getByRole('button', { name: 'Reset' }),
    );

    expect(await screen.findByText('Failed to reset. Please try again.')).toBeInTheDocument();
    expect(screen.getAllByRole('textbox')[0]).toHaveValue('my edit');
    expect(screen.getAllByRole('button', { name: /save/i })[0]).not.toBeDisabled();
  });

  it('keeps unsaved edits in one card when the other prompt is saved', () => {
    const { rerender } = render(
      <SystemPromptSettings
        prompts={mockPrompts}
        isLoading={false}
        error={null}
        onUpdate={vi.fn()}
        onReset={vi.fn()}
      />,
    );

    fireEvent.change(screen.getAllByRole('textbox')[0], { target: { value: 'chat draft' } });

    rerender(
      <SystemPromptSettings
        prompts={[
          mockPrompts[0],
          { ...mockPrompts[1], body: 'Saved summary', updated_at: '2026-04-10T00:00:00Z' },
        ]}
        isLoading={false}
        error={null}
        onUpdate={vi.fn()}
        onReset={vi.fn()}
      />,
    );

    const textareas = screen.getAllByRole('textbox');
    expect(textareas[0]).toHaveValue('chat draft');
    expect(textareas[1]).toHaveValue('Saved summary');
  });

  it('does not call onReset when Reset is cancelled', async () => {
    const onReset = vi.fn();

    render(
      <SystemPromptSettings
        prompts={mockPrompts}
        isLoading={false}
        error={null}
        onUpdate={vi.fn()}
        onReset={onReset}
      />,
    );

    fireEvent.click(screen.getAllByRole('button', { name: 'Reset to default' })[0]);
    fireEvent.click(
      within(await screen.findByRole('dialog')).getByRole('button', { name: 'Cancel' }),
    );

    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(onReset).not.toHaveBeenCalled();
  });

  it('renders an Available variables details block per card', () => {
    render(
      <SystemPromptSettings
        prompts={mockPrompts}
        isLoading={false}
        error={null}
        onUpdate={vi.fn()}
        onReset={vi.fn()}
      />,
    );

    const details = screen.getAllByText('Available variables');
    expect(details).toHaveLength(2);
  });

  it('lists all four variable names in each details block', () => {
    render(
      <SystemPromptSettings
        prompts={mockPrompts}
        isLoading={false}
        error={null}
        onUpdate={vi.fn()}
        onReset={vi.fn()}
      />,
    );

    for (const name of ['{entry_title}', '{transcript}', '{speakers}', '{additional_context}']) {
      const matches = screen.getAllByText(name);
      expect(matches.length).toBeGreaterThanOrEqual(2);
    }
  });

  it('keeps Available variables collapsed by default', () => {
    const { container } = render(
      <SystemPromptSettings
        prompts={mockPrompts}
        isLoading={false}
        error={null}
        onUpdate={vi.fn()}
        onReset={vi.fn()}
      />,
    );

    const detailsElements = container.querySelectorAll('details');
    expect(detailsElements.length).toBe(2);
    for (const el of detailsElements) {
      expect(el.hasAttribute('open')).toBe(false);
    }
  });
});
