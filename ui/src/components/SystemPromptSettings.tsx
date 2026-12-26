import React, { useEffect, useState } from 'react';

import { SystemPrompt } from '../types';
import { errorFrom } from '../utils/errors';
import { useConfirm } from '../hooks/useConfirm';

const TASK_LABELS: Record<string, string> = {
  chat: 'Chat',
  summary: 'Summary',
};

const TASK_DESCRIPTIONS: Record<string, string> = {
  chat: 'System prompt sent to the AI when a user chats with a transcript.',
  summary:
    'System prompt sent to the AI when generating a transcript summary. The transcript is passed as the user message; placeholders below let you also reference entry data inside the system prompt.',
};

const TASK_VARIABLES: Record<string, Array<{ name: string; description: string }>> = {
  chat: [
    { name: 'entry_title', description: 'Title of the entry' },
    { name: 'transcript', description: 'Full transcript text' },
    { name: 'speakers', description: 'Speakers list (may be empty)' },
    { name: 'additional_context', description: 'Additional context (may be empty)' },
  ],
  summary: [
    { name: 'entry_title', description: 'Title of the entry' },
    { name: 'transcript', description: 'Full transcript text' },
    { name: 'speakers', description: 'Speakers list (may be empty)' },
    { name: 'additional_context', description: 'Additional context (may be empty)' },
  ],
};

interface SystemPromptSettingsProps {
  prompts: SystemPrompt[];
  isLoading: boolean;
  error: string | null;
  onUpdate: (task: string, body: string) => Promise<void>;
  onReset: (task: string) => Promise<void>;
}

interface CardState {
  body: string;
  // The server version this card was loaded from
  updatedAt: string;
  dirty: boolean;
  saving: boolean;
  saveError: string | null;
}

export const SystemPromptSettings: React.FC<SystemPromptSettingsProps> = ({
  prompts,
  isLoading,
  error,
  onUpdate,
  onReset,
}) => {
  const [cardStates, setCardStates] = useState<Record<string, CardState>>({});
  const { confirm, confirmDialog } = useConfirm();

  useEffect(() => {
    // Reload only the cards whose prompt changed on the server, so saving or
    // resetting one prompt keeps unsaved edits in the other.
    setCardStates((prev) => {
      const next: Record<string, CardState> = {};
      for (const prompt of prompts) {
        const current = prev[prompt.task];
        next[prompt.task] =
          current && current.updatedAt === prompt.updated_at
            ? current
            : {
                body: prompt.body,
                updatedAt: prompt.updated_at,
                dirty: false,
                saving: false,
                saveError: null,
              };
      }
      return next;
    });
  }, [prompts]);

  const handleChange = (task: string, value: string) => {
    setCardStates((prev) => ({
      ...prev,
      [task]: { ...prev[task], body: value, dirty: true, saveError: null },
    }));
  };

  const handleSave = async (task: string) => {
    const body = cardStates[task]?.body ?? '';
    setCardStates((prev) => ({
      ...prev,
      [task]: { ...prev[task], saving: true, saveError: null },
    }));

    try {
      await onUpdate(task, body);
      setCardStates((prev) => ({
        ...prev,
        [task]: { ...prev[task], saving: false, dirty: false },
      }));
    } catch (err) {
      setCardStates((prev) => ({
        ...prev,
        [task]: {
          ...prev[task],
          saving: false,
          // The API says what is wrong with the prompt (blank, unknown placeholder, ...)
          saveError: errorFrom(err, 'Failed to save. Please try again.'),
        },
      }));
    }
  };

  const handleReset = async (task: string) => {
    const confirmed = await confirm({
      title: 'Reset to the default prompt?',
      description: 'Your edits to this prompt will be lost.',
      confirmLabel: 'Reset',
    });
    if (!confirmed) {
      return;
    }

    setCardStates((prev) => ({
      ...prev,
      [task]: { ...prev[task], saving: true, saveError: null },
    }));

    try {
      await onReset(task);
      setCardStates((prev) => ({
        ...prev,
        [task]: { ...prev[task], saving: false, dirty: false },
      }));
    } catch (err) {
      // Nothing was reset: keep the edits and say so
      setCardStates((prev) => ({
        ...prev,
        [task]: {
          ...prev[task],
          saving: false,
          saveError: errorFrom(err, 'Failed to reset. Please try again.'),
        },
      }));
    }
  };

  if (isLoading) {
    return <div className="p-6 text-sm text-gray-500">Loading system prompts...</div>;
  }

  if (error) {
    return <div className="p-6 text-sm text-red-600">{error}</div>;
  }

  const tasks = ['chat', 'summary'];

  return (
    <div className="flex flex-col gap-4 p-6">
      {tasks.map((task) => {
        const state = cardStates[task];
        if (!state) {
          return null;
        }
        const isBlank = state.body.trim() === '';

        return (
          <div key={task} className="rounded-lg border border-gray-200 bg-white p-4">
            <div className="mb-1 text-sm font-semibold text-gray-800">{TASK_LABELS[task]}</div>
            <div className="mb-2 text-xs text-gray-500">{TASK_DESCRIPTIONS[task]}</div>
            <details className="mb-3 text-xs text-gray-500">
              <summary className="cursor-pointer select-none">Available variables</summary>
              <ul className="mt-2 space-y-1 pl-4">
                {TASK_VARIABLES[task].map((v) => (
                  <li key={v.name}>
                    <code className="rounded bg-gray-100 px-1 py-0.5 font-mono text-[11px]">
                      {`{${v.name}}`}
                    </code>
                    <span className="ml-2">— {v.description}</span>
                  </li>
                ))}
              </ul>
            </details>
            <textarea
              className="w-full rounded border border-gray-300 p-2 font-mono text-xs leading-relaxed focus:outline-none focus:ring-2 focus:ring-blue-500 disabled:bg-gray-50 disabled:text-gray-500"
              rows={8}
              value={state.body}
              // Locked while a save or reset is in flight: its response replaces
              // the body, which would drop anything typed in the meantime.
              disabled={state.saving}
              onChange={(event) => handleChange(task, event.target.value)}
            />
            {isBlank && (
              <div className="mt-1 text-xs text-red-600">
                A system prompt cannot be empty. Reset it to restore the default.
              </div>
            )}
            {state.saveError && <div className="mt-1 text-xs text-red-600">{state.saveError}</div>}
            <div className="mt-3 flex gap-2">
              <button
                className="rounded bg-blue-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-blue-700 disabled:opacity-50"
                disabled={!state.dirty || state.saving || isBlank}
                onClick={() => handleSave(task)}
              >
                {state.saving ? 'Saving...' : 'Save'}
              </button>
              <button
                className="rounded border border-gray-300 px-3 py-1.5 text-xs font-medium text-gray-600 hover:bg-gray-50 disabled:opacity-50"
                disabled={state.saving}
                onClick={() => handleReset(task)}
              >
                Reset to default
              </button>
            </div>
          </div>
        );
      })}
      {confirmDialog}
    </div>
  );
};
