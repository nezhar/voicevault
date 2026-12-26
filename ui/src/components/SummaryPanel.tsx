import React, { useEffect, useRef, useState } from 'react';
import { Sparkles } from 'lucide-react';

import { useCan } from '../hooks/useCan';
import { modelLabel, useModelPreference } from '../hooks/useModels';
import { entryApi } from '../services/api';
import { Entry } from '../types';
import { errorFrom } from '../utils/errors';
import { Markdown } from './Markdown';
import { ModelSelect } from './ModelSelect';
import { Button } from './ui/Button';

interface SummaryPanelProps {
  entry: Entry;
  // The user's role lets them change the entry (owner or project editor); writing a
  // summary stores it, so it takes that as well as entries.summarize.
  canEdit: boolean;
  // A new summary was stored, with the model that wrote it
  onSummarized: (summary: string, model: string | null) => void;
}

/** The stored summary and the model that wrote it; writes a new one on request. */
export const SummaryPanel: React.FC<SummaryPanelProps> = ({ entry, canEdit, onSummarized }) => {
  const can = useCan();
  const { models, choice, model, setModel } = useModelPreference('llm');
  const [writing, setWriting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // A summary of another entry that arrives after the page moved on is dropped.
  const entryId = useRef(entry.id);
  entryId.current = entry.id;

  useEffect(() => setError(null), [entry.id]);

  const hasTranscript =
    (entry.status === 'READY' || entry.status === 'COMPLETE') && !!entry.transcript?.trim();
  const canSummarize = hasTranscript && canEdit && can('entries.summarize', entry.project_id);

  const handleWrite = async () => {
    const forEntry = entry.id;
    setWriting(true);
    setError(null);
    try {
      const response = await entryApi.generateSummary(forEntry, model);
      if (entryId.current === forEntry) onSummarized(response.summary, response.model ?? null);
    } catch (err) {
      if (entryId.current === forEntry) {
        setError(errorFrom(err, 'The summary could not be written. Please try again.'));
      }
    } finally {
      if (entryId.current === forEntry) setWriting(false);
    }
  };

  return (
    <div className="space-y-4">
      {entry.summary ? (
        <div>
          <div className="text-sm leading-relaxed text-gray-800">
            <Markdown>{entry.summary}</Markdown>
          </div>
          {entry.summary_model && (
            <p className="mt-3 text-xs text-gray-500">
              Written by {modelLabel(models?.llm, entry.summary_model)}
            </p>
          )}
        </div>
      ) : (
        <p className="text-sm text-gray-500">
          {hasTranscript
            ? 'No summary yet.'
            : 'A summary can be written once the transcript is ready.'}
        </p>
      )}

      {canSummarize && (
        <div className="flex flex-wrap items-end gap-2 border-t border-gray-100 pt-4">
          {choice && (
            <div className="min-w-0 flex-1">
              <label htmlFor="summary-model" className="block text-xs font-medium text-gray-600">
                Model
              </label>
              <ModelSelect
                id="summary-model"
                choice={choice}
                value={model}
                onChange={setModel}
                disabled={writing}
                className="mt-1 block w-full rounded-control border border-gray-300 bg-white px-2 py-1.5 text-sm focus:border-primary-500 focus:outline-none focus:ring-primary-500 disabled:opacity-50"
              />
            </div>
          )}
          <Button variant="primary" icon={Sparkles} loading={writing} onClick={handleWrite}>
            {writing ? 'Writing…' : entry.summary ? 'Write a new summary' : 'Write a summary'}
          </Button>
        </div>
      )}

      {writing && (
        <p className="text-xs text-gray-500" role="status">
          Writing the summary. A long transcript is read in sections first, which takes a while.
        </p>
      )}
      {error && (
        <p
          className="rounded-control border border-danger-200 bg-danger-50 px-3 py-2 text-sm text-danger-700"
          role="alert"
        >
          {error}
        </p>
      )}
    </div>
  );
};
