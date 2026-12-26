import React, { useState } from 'react';
import {
  MessageCircle,
  Upload,
  Link,
  Trash2,
  Archive,
  RotateCcw,
  Tag,
  PlayCircle,
  FolderOpen,
  FolderInput,
  PenLine,
  Clock,
  Languages,
  Users,
} from 'lucide-react';
import { Entry, Project, entryPermissions, isTranscriptEditable } from '../types';
import { useCan } from '../hooks/useCan';
import { EntryPanel, pathForRoute } from '../hooks/useRoute';
import { formatDateTime, formatDuration, formatRelative, summaryPreview } from '../utils/format';
import { languageName } from '../utils/languages';
import { EntryProgress, EntryStatusBadge } from './EntryStatusBadge';
import { Badge } from './ui/Badge';
import { ActionMenu } from './ui/Menu';

export interface OpenEntryOptions {
  panel?: EntryPanel;
  editTranscript?: boolean;
}

interface EntryCardProps {
  entry: Entry;
  projects: Project[];
  currentUserId?: string;
  // Opens the entry page, at a tab or with the transcript in edit mode.
  onOpen: (entry: Entry, options?: OpenEntryOptions) => void;
  onDelete: (entry: Entry) => void;
  onToggleArchive: (entry: Entry, archived: boolean) => Promise<void>;
  onEditMetadata: (entry: Entry) => void;
  onMoveEntry: (entry: Entry) => void;
}

// What the card says about the content: the summary's opening, else the transcript's.
const previewOf = (entry: Entry) => {
  const summary = entry.summary ? summaryPreview(entry.summary) : '';
  if (summary) return summary;
  const transcript = entry.transcript?.trim() ?? '';
  return transcript.length > 200 ? `${transcript.slice(0, 200).trimEnd()}…` : transcript;
};

export const EntryCard: React.FC<EntryCardProps> = ({
  entry,
  projects,
  currentUserId,
  onOpen,
  onDelete,
  onToggleArchive,
  onEditMetadata,
  onMoveEntry,
}) => {
  const [isUpdatingArchive, setIsUpdatingArchive] = useState(false);
  const canChat = entry.status === 'READY' && !!entry.transcript;
  const canToggleArchive = entry.status === 'READY';
  const can = useCan();
  const rolePerms = entryPermissions(entry, currentUserId, projects);
  const perms = {
    canEdit: rolePerms.canEdit && can('entries.edit', entry.project_id),
    canDelete: rolePerms.canDelete && can('entries.delete', entry.project_id),
  };
  const project = entry.project_id ? projects.find((p) => p.id === entry.project_id) : undefined;
  const isEntryOwner = !!currentUserId && entry.owner?.id === currentUserId;
  const preview = previewOf(entry);
  const showStatus = entry.status === 'ERROR' || entry.status === 'COMPLETE';
  const duration =
    entry.duration_seconds != null && entry.duration_seconds > 0
      ? formatDuration(entry.duration_seconds)
      : '';

  // Neither asks first: both show a toast with Undo, and report their own errors.
  const handleArchiveToggle = async () => {
    setIsUpdatingArchive(true);
    try {
      await onToggleArchive(entry, !entry.archived);
    } finally {
      setIsUpdatingArchive(false);
    }
  };

  return (
    <article className="relative flex flex-col rounded-card border border-gray-200 bg-white p-4 transition-shadow hover:shadow-md">
      {/* The title's link covers the whole card, so a click anywhere opens the page */}
      <div className="flex items-start gap-2">
        {entry.source_type === 'upload' ? (
          <Upload
            className="mt-1 h-4 w-4 shrink-0 text-gray-400"
            role="img"
            aria-label="Uploaded file"
          />
        ) : (
          <Link
            className="mt-1 h-4 w-4 shrink-0 text-gray-400"
            role="img"
            aria-label="Imported link"
          />
        )}
        <h3 className="min-w-0 flex-1 font-medium text-gray-900" title={entry.title}>
          <a
            href={pathForRoute({ kind: 'entry', entryId: entry.id })}
            onClick={(event) => {
              // A new tab or window (modifier keys, middle click) goes the browser's way.
              if (
                event.button !== 0 ||
                event.metaKey ||
                event.ctrlKey ||
                event.shiftKey ||
                event.altKey
              ) {
                return;
              }
              event.preventDefault();
              onOpen(entry);
            }}
            className="line-clamp-2 break-words rounded-sm after:absolute after:inset-0 after:rounded-card after:content-[''] hover:text-primary-700 focus:outline-none focus-visible:after:ring-2 focus-visible:after:ring-primary-500"
          >
            {entry.title}
          </a>
        </h3>
        <div className="-mr-2 -mt-2">
          <ActionMenu
            label={`Actions for ${entry.title}`}
            items={[
              canChat && {
                label: 'Chat with transcript',
                icon: MessageCircle,
                onSelect: () => onOpen(entry, { panel: 'chat' }),
              },
              entry.has_audio && {
                label: 'Play audio',
                icon: PlayCircle,
                onSelect: () => onOpen(entry, { panel: 'transcript' }),
              },
              perms.canEdit &&
                isTranscriptEditable(entry) && {
                  label: 'Edit transcript',
                  icon: PenLine,
                  onSelect: () => onOpen(entry, { panel: 'transcript', editTranscript: true }),
                },
              perms.canEdit && {
                label: 'Edit details',
                icon: Tag,
                onSelect: () => onEditMetadata(entry),
              },
              isEntryOwner && {
                label: 'Move to project',
                icon: FolderInput,
                onSelect: () => onMoveEntry(entry),
              },
              'divider',
              canToggleArchive &&
                perms.canEdit && {
                  label: entry.archived ? 'Unarchive' : 'Archive',
                  icon: entry.archived ? RotateCcw : Archive,
                  disabled: isUpdatingArchive,
                  onSelect: () => void handleArchiveToggle(),
                },
              perms.canDelete && {
                label: 'Delete',
                icon: Trash2,
                tone: 'danger',
                onSelect: () => onDelete(entry),
              },
            ]}
          />
        </div>
      </div>

      {/* What it is: state while it is not simply ready, then length, language, speakers */}
      <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-gray-500">
        {showStatus && <EntryStatusBadge status={entry.status} />}
        <EntryProgress entry={entry} />
        {duration && (
          <span className="inline-flex items-center gap-1" title="Length">
            <Clock className="h-3.5 w-3.5" aria-hidden="true" />
            <span className="sr-only">Length </span>
            {duration}
          </span>
        )}
        {entry.language && (
          <span className="inline-flex items-center gap-1" title={languageName(entry.language)}>
            <Languages className="h-3.5 w-3.5" aria-hidden="true" />
            <span className="sr-only">{languageName(entry.language)}</span>
            <span aria-hidden="true">{entry.language.toUpperCase()}</span>
          </span>
        )}
        {entry.speakers && (
          <span className="inline-flex min-w-0 items-center gap-1" title={entry.speakers}>
            <Users className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            <span className="sr-only">Speakers: </span>
            <span className="max-w-[12rem] truncate">{entry.speakers}</span>
          </span>
        )}
      </div>

      {preview && <p className="mt-3 line-clamp-3 text-sm text-gray-600">{preview}</p>}

      {entry.error_message && (
        <div
          className={`mt-3 rounded-control border p-2 text-sm ${
            entry.status === 'ERROR'
              ? 'border-danger-200 bg-danger-50 text-danger-700'
              : 'border-primary-200 bg-primary-50 text-primary-700'
          }`}
        >
          {entry.error_message}
        </div>
      )}

      <div className="mt-auto flex flex-wrap items-center gap-2 pt-3 text-xs text-gray-500">
        {project && (
          <Badge icon={FolderOpen} title={`Project: ${project.name}`} className="max-w-[10rem]">
            {project.name}
          </Badge>
        )}
        {entry.transcript_edited && (
          <Badge tone="warning" icon={PenLine} title="The transcript has manual corrections">
            Edited
          </Badge>
        )}
        <span className="ml-auto whitespace-nowrap">
          <time dateTime={entry.created_at} title={formatDateTime(entry.created_at)}>
            {formatRelative(entry.created_at)}
          </time>
          {entry.owner && !isEntryOwner && <> · {entry.owner.display_name}</>}
        </span>
      </div>
    </article>
  );
};
