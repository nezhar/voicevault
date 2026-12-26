import React from 'react';
import { Archive, Mic, Plus, RefreshCw, SearchX } from 'lucide-react';
import { EntryCard, OpenEntryOptions } from './EntryCard';
import { Entry, Project } from '../types';
import { Button, IconButton } from './ui/Button';
import { EmptyState } from './ui/EmptyState';
import { Skeleton } from './ui/Skeleton';

interface EntryListProps {
  /** The list's name: "All entries", "My entries" or the project's. */
  title: string;
  entries: Entry[];
  total: number;
  hasMore: boolean;
  loading: boolean;
  isLoadingMore: boolean;
  isArchivedView: boolean;
  onShowArchived: (archived: boolean) => void;
  projects: Project[];
  currentUserId?: string;
  onRefresh: () => void;
  onOpen: (entry: Entry, options?: OpenEntryOptions) => void;
  onDelete: (entry: Entry) => void;
  onToggleArchive: (entry: Entry, archived: boolean) => Promise<void>;
  onEditMetadata: (entry: Entry) => void;
  onMoveEntry: (entry: Entry) => void;
  onLoadMore: () => void;
  searchQuery?: string;
  onClearSearch?: () => void;
  /** Offered in an empty list, to users who may add entries. */
  onAdd?: () => void;
}

const SKELETON_CARDS = 6;

const CardSkeleton = () => (
  <div className="flex flex-col gap-3 rounded-card border border-gray-200 bg-white p-4">
    <Skeleton className="h-5 w-3/4" />
    <Skeleton className="h-3 w-1/3" />
    <div className="space-y-2 pt-1">
      <Skeleton className="h-3 w-full" />
      <Skeleton className="h-3 w-5/6" />
    </div>
    <Skeleton className="mt-2 h-3 w-1/4 self-end" />
  </div>
);

const toggleClass = (active: boolean) =>
  `min-h-10 rounded-md px-3 text-sm font-medium transition-colors sm:min-h-8 ${
    active ? 'bg-gray-900 text-white' : 'text-gray-600 hover:text-gray-900'
  }`;

export const EntryList: React.FC<EntryListProps> = ({
  title,
  entries,
  total,
  hasMore,
  loading,
  isLoadingMore,
  isArchivedView,
  onShowArchived,
  projects,
  currentUserId,
  onRefresh,
  onOpen,
  onDelete,
  onToggleArchive,
  onEditMetadata,
  onMoveEntry,
  onLoadMore,
  searchQuery = '',
  onClearSearch,
  onAdd,
}) => {
  const noun = searchQuery
    ? total === 1
      ? 'result'
      : 'results'
    : `${isArchivedView ? 'archived ' : ''}${total === 1 ? 'entry' : 'entries'}`;
  const count = `${entries.length < total ? `Showing ${entries.length} of ${total}` : total} ${noun}${
    searchQuery ? ` for “${searchQuery}”` : ''
  }`;

  const empty = searchQuery ? (
    <EmptyState
      icon={SearchX}
      title="No results"
      description={
        <>
          Nothing {isArchivedView ? 'archived ' : ''}matches “{searchQuery}”. Try another word.
        </>
      }
      action={
        onClearSearch && (
          <Button size="sm" onClick={onClearSearch}>
            Clear search
          </Button>
        )
      }
    />
  ) : isArchivedView ? (
    <EmptyState
      icon={Archive}
      title="No archived entries"
      description="Archive a finished entry to keep it out of the list. It stays searchable here."
    />
  ) : (
    <EmptyState
      icon={Mic}
      title="No entries yet"
      description="Upload a recording, import a link or paste a transcript to get started."
      action={
        onAdd && (
          <Button variant="primary" icon={Plus} onClick={onAdd}>
            New entry
          </Button>
        )
      }
    />
  );

  return (
    <section className="space-y-4" aria-labelledby="entry-list-title">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="min-w-0">
          <h2 id="entry-list-title" className="truncate text-xl font-semibold text-gray-900">
            {title}
          </h2>
          <p className="mt-1 min-h-5 text-sm text-gray-500">
            {loading || entries.length === 0 ? '' : count}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <div
            role="group"
            aria-label="Show"
            className="inline-flex rounded-control border border-gray-200 bg-white p-0.5"
          >
            <button
              type="button"
              aria-pressed={!isArchivedView}
              onClick={() => onShowArchived(false)}
              className={toggleClass(!isArchivedView)}
            >
              Active
            </button>
            <button
              type="button"
              aria-pressed={isArchivedView}
              onClick={() => onShowArchived(true)}
              className={toggleClass(isArchivedView)}
            >
              Archived
            </button>
          </div>
          <IconButton icon={RefreshCw} label="Refresh" onClick={onRefresh} />
        </div>
      </div>

      {loading ? (
        <div role="status" className="grid gap-3 sm:gap-4 md:grid-cols-2 lg:grid-cols-3">
          <span className="sr-only">Loading entries…</span>
          {Array.from({ length: SKELETON_CARDS }, (_, index) => (
            <CardSkeleton key={index} />
          ))}
        </div>
      ) : entries.length === 0 ? (
        empty
      ) : (
        <div className="grid gap-3 sm:gap-4 md:grid-cols-2 lg:grid-cols-3">
          {entries.map((entry) => (
            <EntryCard
              key={entry.id}
              entry={entry}
              projects={projects}
              currentUserId={currentUserId}
              onOpen={onOpen}
              onDelete={onDelete}
              onToggleArchive={onToggleArchive}
              onEditMetadata={onEditMetadata}
              onMoveEntry={onMoveEntry}
            />
          ))}
        </div>
      )}

      {!loading && hasMore && (
        <div className="flex justify-center pt-4">
          <Button onClick={onLoadMore} loading={isLoadingMore} className="w-full sm:w-auto">
            {isLoadingMore ? 'Loading…' : 'Load more'}
          </Button>
        </div>
      )}
    </section>
  );
};
