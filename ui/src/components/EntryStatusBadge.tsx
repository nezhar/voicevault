import React from 'react';
import { AlertCircle, CheckCircle, Clock } from 'lucide-react';

import { Entry, EntryStatus } from '../types';
import { Badge, BadgeTone } from './ui/Badge';

const STATUS: Record<EntryStatus, { label: string; tone: BadgeTone; icon: typeof Clock }> = {
  NEW: { label: 'Queued', tone: 'primary', icon: Clock },
  IN_PROGRESS: { label: 'Processing', tone: 'warning', icon: Clock },
  READY: { label: 'Ready', tone: 'success', icon: CheckCircle },
  COMPLETE: { label: 'Complete', tone: 'success', icon: CheckCircle },
  ERROR: { label: 'Error', tone: 'danger', icon: AlertCircle },
};

/** The entry's processing state as a small coloured pill. */
export const EntryStatusBadge: React.FC<{ status: EntryStatus }> = ({ status }) => {
  const info = STATUS[status] ?? { label: status, tone: 'neutral' as const, icon: Clock };
  return (
    <Badge tone={info.tone} icon={info.icon}>
      {info.label}
    </Badge>
  );
};

// The workers' steps: links are downloaded first (IN_PROGRESS without audio), uploads
// already have their audio. NEW waits for a worker; IN_PROGRESS with audio is transcribing.
const processingSteps = (entry: Entry) => {
  const steps =
    entry.source_type === 'url'
      ? ['Queued', 'Downloading', 'Transcribing']
      : ['Queued', 'Transcribing'];
  const current =
    entry.status === 'NEW'
      ? 0
      : entry.source_type === 'url' && !entry.has_audio
        ? 1
        : steps.length - 1;
  return { steps, current };
};

/**
 * Where a NEW or IN_PROGRESS entry is on its way to READY, as steps and the current
 * step's name; nothing for other states.
 */
export const EntryProgress: React.FC<{ entry: Entry }> = ({ entry }) => {
  if (entry.status !== 'NEW' && entry.status !== 'IN_PROGRESS') return null;
  const { steps, current } = processingSteps(entry);
  return (
    <span className="inline-flex items-center gap-2 text-xs font-medium text-primary-700">
      <span className="flex gap-1" aria-hidden="true">
        {steps.map((step, index) => (
          <span
            key={step}
            className={`h-1.5 w-5 rounded-full ${
              index < current
                ? 'bg-primary-600'
                : index === current
                  ? 'animate-pulse bg-primary-400'
                  : 'bg-gray-200'
            }`}
          />
        ))}
      </span>
      {steps[current]}
      <span className="sr-only">
        , step {current + 1} of {steps.length}.
      </span>
    </span>
  );
};
