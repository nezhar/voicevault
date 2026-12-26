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
} from 'lucide-react';
import { Entry, Project, entryPermissions, isTranscriptEditable } from '../types';
import { useCan } from '../hooks/useCan';
import { EntryPanel, pathForRoute } from '../hooks/useRoute';
import { EntryStatusBadge } from './EntryStatusBadge';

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

// 40px touch targets in the rail: a row under the card on phones, a column beside it from sm up.
const railButton =
  'flex min-h-10 min-w-10 items-center justify-center rounded-md transition-colors';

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
  const canChat = entry.status === 'READY' && entry.transcript;
  const canToggleArchive = entry.status === 'READY';
  const hasMetadata = !!(entry.speakers || entry.additional_context);
  const hasAudio = !!entry.has_audio;
  const can = useCan();
  const rolePerms = entryPermissions(entry, currentUserId, projects);
  const perms = {
    canEdit: rolePerms.canEdit && can('entries.edit', entry.project_id),
    canDelete: rolePerms.canDelete && can('entries.delete', entry.project_id),
  };
  const project = entry.project_id ? projects.find((p) => p.id === entry.project_id) : undefined;
  const isEntryOwner = !!currentUserId && entry.owner?.id === currentUserId;

  // Neither asks first: both show a toast with Undo, and report their own errors.
  const handleDelete = (e: React.MouseEvent) => {
    e.stopPropagation();
    onDelete(entry);
  };

  const handleArchiveToggle = async (e: React.MouseEvent) => {
    e.stopPropagation();
    setIsUpdatingArchive(true);
    try {
      await onToggleArchive(entry, !entry.archived);
    } finally {
      setIsUpdatingArchive(false);
    }
  };

  const formatDate = (dateString: string) => {
    return new Date(dateString).toLocaleDateString('en-US', {
      month: 'short',
      day: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
      hour12: false,
    });
  };

  return (
    <div className="flex flex-col rounded-lg border border-gray-200 bg-white transition-shadow hover:shadow-md sm:flex-row">
      {/* Main content: the title's link covers it all, so a click anywhere opens the page */}
      <div className="relative min-w-0 flex-1 p-4">
        {/* Header */}
        <div className="flex items-center space-x-2 mb-3">
          {entry.source_type === 'upload' ? (
            <Upload className="h-4 w-4 text-gray-400 flex-shrink-0" />
          ) : (
            <Link className="h-4 w-4 text-gray-400 flex-shrink-0" />
          )}
          <h3 className="font-medium text-gray-900 truncate" title={entry.title}>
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
              className="rounded-sm after:absolute after:inset-0 after:rounded-lg after:content-[''] hover:text-primary-700 focus:outline-none focus-visible:after:ring-2 focus-visible:after:ring-primary-500"
            >
              {entry.title}
            </a>
          </h3>
        </div>

        {/* Status */}
        <div className="mb-3 flex flex-wrap items-center gap-2">
          <EntryStatusBadge status={entry.status} />
          {project && (
            <span
              className="inline-flex items-center gap-1 rounded-full border border-gray-200 bg-gray-50 px-2.5 py-0.5 text-xs font-medium text-gray-600"
              title={`Project: ${project.name}`}
            >
              <FolderOpen className="h-3 w-3" />
              <span className="max-w-[8rem] truncate">{project.name}</span>
            </span>
          )}
          {entry.transcript_edited && (
            <span
              className="inline-flex items-center gap-1 rounded-full border border-amber-200 bg-amber-50 px-2.5 py-0.5 text-xs font-medium text-amber-700"
              title="The transcript has manual corrections"
            >
              <PenLine className="h-3 w-3" />
              Edited
            </span>
          )}
        </div>

        {/* Content preview */}
        {entry.transcript && (
          <div className="mb-3">
            <p className="text-sm text-gray-600 line-clamp-3">
              {entry.transcript.substring(0, 120)}
              {entry.transcript.length > 120 && '...'}
            </p>
          </div>
        )}

        {/* Status message */}
        {entry.error_message && (
          <div
            className={`mb-3 p-2 rounded text-sm ${
              entry.status === 'ERROR'
                ? 'bg-red-50 border border-red-200 text-red-600'
                : 'bg-blue-50 border border-blue-200 text-blue-600'
            }`}
          >
            {entry.error_message}
          </div>
        )}

        {/* Footer */}
        <div className="flex items-center pt-3 border-t border-gray-100">
          <span className="text-xs text-gray-500">{formatDate(entry.created_at)}</span>
        </div>
      </div>

      {/* Action rail */}
      <div className="flex flex-wrap items-center gap-1 border-t border-gray-100 p-2 sm:flex-col sm:flex-nowrap sm:border-l sm:border-t-0 sm:px-2 sm:py-3">
        {perms.canEdit && (
          <button
            onClick={(e) => {
              e.stopPropagation();
              onEditMetadata(entry);
            }}
            className={`${railButton} hover:text-primary-600 ${
              hasMetadata ? 'text-primary-600' : 'text-gray-400'
            }`}
            title={hasMetadata ? 'Edit metadata (set)' : 'Add metadata'}
            aria-label="Edit entry metadata"
          >
            <Tag className="h-4 w-4" />
          </button>
        )}

        {hasAudio && (
          <button
            onClick={(e) => {
              e.stopPropagation();
              onOpen(entry, { panel: 'transcript' });
            }}
            className={`${railButton} text-gray-400 hover:text-primary-600`}
            title="Play audio"
            aria-label="Play audio"
          >
            <PlayCircle className="h-4 w-4" />
          </button>
        )}

        {perms.canEdit && isTranscriptEditable(entry) && (
          <button
            onClick={(e) => {
              e.stopPropagation();
              onOpen(entry, { panel: 'transcript', editTranscript: true });
            }}
            className={`${railButton} text-gray-400 hover:text-primary-600`}
            title="Edit transcript"
            aria-label="Edit transcript"
          >
            <PenLine className="h-4 w-4" />
          </button>
        )}

        {canToggleArchive && perms.canEdit && (
          <button
            onClick={handleArchiveToggle}
            disabled={isUpdatingArchive}
            className={`${railButton} text-gray-400 hover:text-primary-600 disabled:opacity-50`}
            title={entry.archived ? 'Unarchive entry' : 'Archive entry'}
            aria-label={entry.archived ? 'Unarchive entry' : 'Archive entry'}
          >
            {entry.archived ? <RotateCcw className="h-4 w-4" /> : <Archive className="h-4 w-4" />}
          </button>
        )}

        {isEntryOwner && (
          <button
            onClick={(e) => {
              e.stopPropagation();
              onMoveEntry(entry);
            }}
            className={`${railButton} text-gray-400 hover:text-primary-600`}
            title="Move to project"
            aria-label="Move to project"
            aria-haspopup="dialog"
          >
            <FolderInput className="h-4 w-4" />
          </button>
        )}

        {perms.canDelete && (
          <>
            <span className="hidden h-px w-4 bg-gray-200 sm:my-1 sm:block" aria-hidden="true" />

            <button
              onClick={handleDelete}
              className={`${railButton} text-gray-400 hover:text-red-600 disabled:opacity-50`}
              title="Delete entry"
              aria-label="Delete entry"
            >
              <Trash2 className="h-4 w-4" />
            </button>
          </>
        )}

        {canChat && (
          <button
            onClick={() => onOpen(entry, { panel: 'chat' })}
            className={`${railButton} ml-auto border border-primary-200 bg-primary-50 text-primary-600 hover:bg-primary-100 sm:ml-0 sm:mt-auto`}
            title="Chat with transcript"
            aria-label="Chat with transcript"
          >
            <MessageCircle className="h-4 w-4" />
          </button>
        )}
      </div>
    </div>
  );
};
