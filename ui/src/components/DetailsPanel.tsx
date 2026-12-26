import React from 'react';
import { PenLine } from 'lucide-react';

import { Entry, Project } from '../types';
import { formatDateTime } from '../utils/format';
import { transcribedWith } from '../utils/models';
import { Button } from './ui/Button';

interface DetailsPanelProps {
  entry: Entry;
  projects: Project[];
  // Set when the user may change the details
  onEdit?: () => void;
}

const Row: React.FC<{ label: string; children: React.ReactNode }> = ({ label, children }) => (
  <div className="grid gap-1 py-2.5 sm:grid-cols-3 sm:gap-4">
    <dt className="text-sm font-medium text-gray-500">{label}</dt>
    <dd className="min-w-0 break-words text-sm text-gray-900 sm:col-span-2">{children}</dd>
  </div>
);

const muted = (text: string) => <span className="text-gray-400">{text}</span>;

const sourceOf = (entry: Entry): React.ReactNode => {
  if (entry.source_type === 'url' && entry.source_url) {
    return (
      <a
        href={entry.source_url}
        target="_blank"
        rel="noopener noreferrer"
        className="text-primary-700 underline decoration-primary-300 hover:decoration-primary-700"
      >
        {entry.source_url}
      </a>
    );
  }
  if (entry.filename) return <>Upload · {entry.filename}</>;
  // A transcript pasted in has neither a file nor audio.
  return entry.has_audio ? 'Upload' : 'Pasted transcript';
};

const transcriptSize = (entry: Entry): string | null => {
  if (entry.transcript_words?.length) {
    return `${entry.transcript_words.length.toLocaleString()} words, with word timestamps`;
  }
  if (entry.transcript_segments?.length) {
    return `${entry.transcript_segments.length.toLocaleString()} segments, with timestamps`;
  }
  if (entry.transcript?.trim()) {
    return `${entry.transcript.trim().split(/\s+/).length.toLocaleString()} words, no timestamps`;
  }
  return null;
};

/** What is known about an entry: source, language, speakers, models and dates. */
export const DetailsPanel: React.FC<DetailsPanelProps> = ({ entry, projects, onEdit }) => {
  const project = entry.project_id ? projects.find((p) => p.id === entry.project_id) : undefined;
  const transcription = transcribedWith(entry);
  const size = transcriptSize(entry);
  // The model asked for, when it is not the one that ran (or nothing ran yet)
  const requested =
    entry.asr_model && entry.asr_model !== entry.transcription_model ? entry.asr_model : null;

  return (
    <div>
      <dl className="divide-y divide-gray-100">
        <Row label="Source">{sourceOf(entry)}</Row>
        <Row label="Project">{project ? project.name : muted('Private')}</Row>
        {entry.owner && <Row label="Owner">{entry.owner.display_name}</Row>}
        <Row label="Language">{entry.language ?? muted('Detected automatically')}</Row>
        <Row label="Speakers">
          {entry.speakers ? (
            <span className="whitespace-pre-wrap">{entry.speakers}</span>
          ) : (
            muted('Not set')
          )}
        </Row>
        <Row label="Additional context">
          {entry.additional_context ? (
            <span className="whitespace-pre-wrap">{entry.additional_context}</span>
          ) : (
            muted('Not set')
          )}
        </Row>
        <Row label="Transcript">
          {size ?? muted('None yet')}
          {entry.transcript_edited && <span className="text-gray-500"> · edited by hand</span>}
        </Row>
        {(transcription || requested) && (
          <Row label="Transcribed with">
            {transcription ?? muted('Not transcribed yet')}
            {requested && (
              <span className="block text-xs text-gray-500">Requested: {requested}</span>
            )}
          </Row>
        )}
        <Row label="Created">{formatDateTime(entry.created_at)}</Row>
        <Row label="Updated">{formatDateTime(entry.updated_at)}</Row>
      </dl>
      {onEdit && (
        <div className="mt-4 border-t border-gray-100 pt-4">
          <Button icon={PenLine} onClick={onEdit}>
            Edit details
          </Button>
        </div>
      )}
    </div>
  );
};
