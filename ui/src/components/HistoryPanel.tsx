import React, { useCallback, useEffect, useState } from 'react';
import { AlertCircle, Loader2 } from 'lucide-react';

import { entryApi } from '../services/api';
import { TranscriptAnnotation } from '../types';
import { errorFrom } from '../utils/errors';
import { formatDateTime, formatRelative } from '../utils/format';

interface HistoryPanelProps {
  entryId: string;
  // Changes when the transcript changed, so the list is read again
  version: string;
}

const formatTime = (seconds: number) => {
  const total = Math.floor(seconds);
  const mm = String(Math.floor(total / 60) % 60).padStart(2, '0');
  const ss = String(total % 60).padStart(2, '0');
  const hours = Math.floor(total / 3600);
  return hours > 0 ? `${hours}:${mm}:${ss}` : `${mm}:${ss}`;
};

const Change: React.FC<{ from: string; to: string }> = ({ from, to }) => (
  <span className="inline-flex flex-wrap items-baseline gap-1 rounded-control bg-gray-50 px-1.5 py-0.5">
    {from && (
      <del className="text-danger-700 decoration-danger-400" aria-label={`removed ${from}`}>
        {from}
      </del>
    )}
    {from && to && <span aria-hidden="true">→</span>}
    {to && (
      <ins className="text-success-700 no-underline" aria-label={`added ${to}`}>
        {to}
      </ins>
    )}
  </span>
);

/** Every saved edit of the transcript, newest first, word by word. */
export const HistoryPanel: React.FC<HistoryPanelProps> = ({ entryId, version }) => {
  const [annotations, setAnnotations] = useState<TranscriptAnnotation[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(
    async (isCurrent: () => boolean = () => true) => {
      setError(null);
      try {
        const result = await entryApi.getAnnotations(entryId);
        if (isCurrent()) setAnnotations(result);
      } catch (err) {
        if (isCurrent()) setError(errorFrom(err, 'The edit history could not be loaded.'));
      }
    },
    [entryId],
  );

  useEffect(() => {
    let current = true;
    void load(() => current);
    return () => {
      current = false;
    };
  }, [load, version]);

  if (error) {
    return (
      <div className="flex items-start gap-2 rounded-control border border-danger-200 bg-danger-50 px-3 py-2 text-sm text-danger-700">
        <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
        <span className="flex-1">{error}</span>
        <button type="button" onClick={() => void load()} className="font-medium underline">
          Retry
        </button>
      </div>
    );
  }
  if (!annotations) {
    return (
      <p className="flex items-center gap-2 text-sm text-gray-500">
        <Loader2 className="h-4 w-4 animate-spin" />
        Loading the edit history…
      </p>
    );
  }
  if (annotations.length === 0) {
    return (
      <p className="text-sm text-gray-500">
        No edits yet. Every line saved in the transcript editor shows up here, with what it changed.
      </p>
    );
  }

  return (
    <ol className="space-y-3" aria-label="Transcript edits, newest first">
      {annotations.map((annotation) => (
        <li
          key={annotation.id}
          className={`rounded-card border px-3 py-2 ${
            annotation.active ? 'border-gray-200' : 'border-dashed border-gray-200 opacity-70'
          }`}
        >
          <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-gray-500">
            <span className="font-medium text-gray-700">Line {annotation.line_index + 1}</span>
            {annotation.start !== null && <span>at {formatTime(annotation.start)}</span>}
            {annotation.author && <span>· {annotation.author.display_name}</span>}
            <time dateTime={annotation.created_at} title={formatDateTime(annotation.created_at)}>
              · {formatRelative(annotation.created_at)}
            </time>
            {!annotation.active && (
              <span
                className="rounded-full border border-gray-200 px-1.5 text-[11px]"
                title="The entry was transcribed again since; this edit is kept as a record only."
              >
                Before retranscription
              </span>
            )}
          </p>
          <p className="mt-1.5 flex flex-wrap gap-1.5 text-sm">
            {annotation.changes.length > 0 ? (
              annotation.changes.map((change, index) => (
                <Change key={index} from={change.from} to={change.to} />
              ))
            ) : (
              <Change from={annotation.previous_text} to={annotation.text} />
            )}
          </p>
        </li>
      ))}
    </ol>
  );
};
