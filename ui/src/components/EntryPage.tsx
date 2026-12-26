import React, { useCallback, useEffect, useRef, useState } from 'react';
import axios from 'axios';
import {
  AlertCircle,
  Archive,
  ArrowLeft,
  Copy,
  FileText,
  FolderInput,
  FolderOpen,
  History,
  Info,
  Link,
  Loader2,
  MessageCircle,
  PenLine,
  RotateCcw,
  Sparkles,
  Trash2,
  Upload,
} from 'lucide-react';

import { useCan } from '../hooks/useCan';
import { useMediaQuery } from '../hooks/useMediaQuery';
import { EntryPanel } from '../hooks/useRoute';
import { useToast } from '../hooks/useToast';
import { entryApi } from '../services/api';
import { Entry, Project, entryPermissions } from '../types';
import { formatDateTime, formatRelative } from '../utils/format';
import { ChatPanel } from './ChatPanel';
import { DetailsPanel } from './DetailsPanel';
import { EntryMetadataModal } from './EntryMetadataModal';
import { EntryStatusBadge } from './EntryStatusBadge';
import { HistoryPanel } from './HistoryPanel';
import { MoveToProjectModal } from './MoveToProjectModal';
import { SubtitleDownloadButton } from './SubtitleDownloadButton';
import { SummaryPanel } from './SummaryPanel';
import { LeaveGuard, TranscriptView } from './TranscriptView';
import { Button } from './ui/Button';

interface EntryPageProps {
  entryId: string;
  // Where a card sent the user: a tab, or the transcript in edit mode
  initialPanel?: EntryPanel;
  editTranscript?: boolean;
  projects: Project[];
  currentUserId?: string;
  // The list the page goes back to, e.g. "All entries" or a project's name
  backLabel: string;
  onBack: () => void;
  // Deletes with the list's undo toast, and leaves the page
  onDelete: (entry: Entry) => void;
  // The entry as last loaded or changed here, for the list the page goes back to
  onEntryChanged?: (entry: Entry) => void;
  // Set by the transcript while editing; the app waits for it before navigating away
  leaveGuardRef: React.MutableRefObject<LeaveGuard | null>;
}

// From lg up the transcript stays on the left and the tabs fill the column beside it.
const WIDE = '(min-width: 1024px)';
const SIDE_PANELS: EntryPanel[] = ['chat', 'summary', 'details', 'history'];
const PANEL_INFO: Record<EntryPanel, { label: string; icon: typeof FileText }> = {
  transcript: { label: 'Transcript', icon: FileText },
  chat: { label: 'Chat', icon: MessageCircle },
  summary: { label: 'Summary', icon: Sparkles },
  details: { label: 'Details', icon: Info },
  history: { label: 'History', icon: History },
};
// A queued entry is read again until the worker is done with it.
const POLL_MS = 5000;

const isProcessing = (entry: Entry) => entry.status === 'NEW' || entry.status === 'IN_PROGRESS';

const quoted = (entry: Entry) => <span className="font-medium">“{entry.title}”</span>;

// Tall panels scroll inside themselves; the page keeps its header in view.
const PANEL_HEIGHT = 'h-[calc(100dvh-13rem)] min-h-[24rem] lg:min-h-[30rem]';

/** One entry on a page of its own: the transcript beside chat, summary, details and history. */
export const EntryPage: React.FC<EntryPageProps> = ({
  entryId,
  initialPanel,
  editTranscript = false,
  projects,
  currentUserId,
  backLabel,
  onBack,
  onDelete,
  onEntryChanged,
  leaveGuardRef,
}) => {
  const can = useCan();
  const toast = useToast();
  const wide = useMediaQuery(WIDE);
  const [entry, setEntry] = useState<Entry | null>(null);
  const [loadError, setLoadError] = useState<'missing' | 'failed' | null>(null);
  const [tab, setTab] = useState<EntryPanel>(initialPanel ?? 'transcript');
  const [editingDetails, setEditingDetails] = useState(false);
  const [moving, setMoving] = useState(false);
  const [archiving, setArchiving] = useState(false);
  const tabRefs = useRef<Partial<Record<EntryPanel, HTMLButtonElement | null>>>({});

  const onEntryChangedRef = useRef(onEntryChanged);
  onEntryChangedRef.current = onEntryChanged;
  const entryRef = useRef(entry);
  entryRef.current = entry;
  // Shows a changed entry and tells the list. Called directly rather than from an
  // effect, so an Undo toast that outlives the page still reaches the list.
  const show = useCallback((updated: Entry) => {
    entryRef.current = updated;
    setEntry(updated);
    onEntryChangedRef.current?.(updated);
  }, []);

  const load = useCallback(async () => {
    try {
      show(await entryApi.getEntry(entryId));
      setLoadError(null);
    } catch (error) {
      if (axios.isAxiosError(error) && error.response?.status === 404) {
        setLoadError('missing');
      } else {
        console.error('Failed to load the entry:', error);
        setLoadError((current) => current ?? 'failed');
      }
    }
  }, [entryId, show]);

  useEffect(() => {
    void load();
  }, [load]);

  const processing = !!entry && isProcessing(entry);
  useEffect(() => {
    if (!processing) return;
    const timer = window.setInterval(() => void load(), POLL_MS);
    return () => window.clearInterval(timer);
  }, [processing, load]);

  // The browser tab names the entry while it is open.
  const title = entry?.title;
  useEffect(() => {
    if (!title) return;
    const previous = document.title;
    document.title = `${title} · VoiceVault`;
    return () => {
      document.title = previous;
    };
  }, [title]);

  if (!entry) {
    return (
      <div className="space-y-4">
        <BackButton label={backLabel} onBack={onBack} />
        {loadError === 'missing' ? (
          <Notice>This entry does not exist, or you have no access to it.</Notice>
        ) : loadError === 'failed' ? (
          <Notice>
            The entry could not be loaded.{' '}
            <button type="button" onClick={() => void load()} className="font-medium underline">
              Try again
            </button>
          </Notice>
        ) : (
          <p className="flex items-center gap-2 text-sm text-gray-500" role="status">
            <Loader2 className="h-4 w-4 animate-spin" />
            Loading the entry…
          </p>
        )}
      </div>
    );
  }

  const rolePerms = entryPermissions(entry, currentUserId, projects);
  const canEdit = rolePerms.canEdit && can('entries.edit', entry.project_id);
  const canDelete = rolePerms.canDelete && can('entries.delete', entry.project_id);
  const isOwner = !!currentUserId && entry.owner?.id === currentUserId;
  const canArchive = canEdit && entry.status === 'READY';
  const project = entry.project_id ? projects.find((p) => p.id === entry.project_id) : undefined;

  const tabs = wide ? SIDE_PANELS : (['transcript', ...SIDE_PANELS] as EntryPanel[]);
  // Wide screens always show the transcript, so its tab stands for the first side panel.
  const shown: EntryPanel = wide && tab === 'transcript' ? 'chat' : tab;
  const transcriptShown = wide || shown === 'transcript';
  const sideShown = wide || shown !== 'transcript';

  const selectTab = (next: EntryPanel) => {
    setTab(next);
    tabRefs.current[next]?.focus();
  };

  const handleTabKey = (event: React.KeyboardEvent) => {
    const index = tabs.indexOf(shown);
    const next =
      event.key === 'ArrowRight'
        ? tabs[(index + 1) % tabs.length]
        : event.key === 'ArrowLeft'
          ? tabs[(index - 1 + tabs.length) % tabs.length]
          : event.key === 'Home'
            ? tabs[0]
            : event.key === 'End'
              ? tabs[tabs.length - 1]
              : null;
    if (!next) return;
    event.preventDefault();
    selectTab(next);
  };

  const handleSaved = (updated: Entry) => show(updated);

  const handleTranscriptChanged = () => void load();

  const handleArchive = async (archived: boolean, isUndo = false) => {
    setArchiving(true);
    try {
      const updated = await entryApi.setArchived(entry.id, archived);
      show(updated);
      if (!isUndo) {
        toast.show({
          message: archived ? <>Archived {quoted(entry)}</> : <>Unarchived {quoted(entry)}</>,
          action: { label: 'Undo', onAction: () => void handleArchive(!archived, true) },
        });
      }
    } catch (error) {
      console.error('Failed to update archive state:', error);
      toast.show({
        tone: 'error',
        message: (
          <>
            Could not {archived ? 'archive' : 'unarchive'} {quoted(entry)}. Please try again.
          </>
        ),
      });
    } finally {
      setArchiving(false);
    }
  };

  const handleMove = async (moved: Entry, projectId: string | null) => {
    show(await entryApi.moveToProject(moved.id, projectId));
  };

  const handleCopyTranscript = async () => {
    try {
      await navigator.clipboard.writeText(entry.transcript ?? '');
      toast.show({ message: 'Copied the transcript', tone: 'success' });
    } catch {
      toast.show({ message: 'The transcript could not be copied.', tone: 'error' });
    }
  };

  const tabBar = (
    <div
      role="tablist"
      aria-label="Entry"
      onKeyDown={handleTabKey}
      className={`flex shrink-0 gap-1 overflow-x-auto ${
        wide ? 'border-b border-gray-200 px-2 pt-2' : 'mb-3 rounded-card bg-gray-100 p-1'
      }`}
    >
      {tabs.map((panel) => {
        const { label, icon: Icon } = PANEL_INFO[panel];
        const selected = panel === shown;
        return (
          <button
            key={panel}
            ref={(element) => {
              tabRefs.current[panel] = element;
            }}
            type="button"
            role="tab"
            id={`entry-tab-${panel}`}
            aria-controls={`entry-panel-${panel}`}
            aria-selected={selected}
            tabIndex={selected ? 0 : -1}
            onClick={() => setTab(panel)}
            className={`inline-flex min-h-10 shrink-0 items-center gap-1.5 px-3 text-sm font-medium transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-primary-500 ${
              wide
                ? `-mb-px border-b-2 ${
                    selected
                      ? 'border-primary-600 text-primary-700'
                      : 'border-transparent text-gray-500 hover:text-gray-800'
                  }`
                : `flex-1 justify-center rounded-control ${
                    selected ? 'bg-white text-gray-900 shadow-sm' : 'text-gray-600'
                  }`
            }`}
          >
            <Icon className="h-4 w-4" />
            {label}
          </button>
        );
      })}
    </div>
  );

  const sidePanel = (panel: EntryPanel, content: React.ReactNode, scrolls = true) => (
    <div
      role="tabpanel"
      id={`entry-panel-${panel}`}
      aria-labelledby={`entry-tab-${panel}`}
      hidden={shown !== panel}
      className={
        shown !== panel
          ? 'hidden'
          : scrolls
            ? 'min-h-0 flex-1 overflow-y-auto p-4'
            : 'flex min-h-0 flex-1 flex-col'
      }
    >
      {content}
    </div>
  );

  return (
    <div className="space-y-4">
      <BackButton label={backLabel} onBack={onBack} />

      <header className="flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
        <div className="min-w-0">
          <h1 className="break-words text-xl font-semibold text-gray-900 sm:text-2xl">
            {entry.title}
          </h1>
          <div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-gray-500">
            <EntryStatusBadge status={entry.status} />
            {entry.transcript_edited && (
              <span
                className="inline-flex items-center gap-1 rounded-full border border-warning-200 bg-warning-50 px-2.5 py-0.5 font-medium text-warning-700"
                title="The transcript has manual corrections"
              >
                <PenLine className="h-3 w-3" />
                Edited
              </span>
            )}
            {entry.archived && (
              <span className="inline-flex items-center gap-1 rounded-full border border-gray-200 bg-gray-50 px-2.5 py-0.5 font-medium text-gray-600">
                <Archive className="h-3 w-3" />
                Archived
              </span>
            )}
            {project && (
              <span className="inline-flex items-center gap-1 rounded-full border border-gray-200 bg-gray-50 px-2.5 py-0.5 font-medium text-gray-600">
                <FolderOpen className="h-3 w-3" />
                {project.name}
              </span>
            )}
            <span className="inline-flex items-center gap-1">
              {entry.source_type === 'url' ? (
                <Link className="h-3 w-3" />
              ) : (
                <Upload className="h-3 w-3" />
              )}
              <time dateTime={entry.created_at} title={formatDateTime(entry.created_at)}>
                Added {formatRelative(entry.created_at)}
              </time>
              {entry.owner && !isOwner && <> by {entry.owner.display_name}</>}
            </span>
          </div>
        </div>

        <div className="flex flex-wrap gap-2 lg:justify-end">
          {canEdit && (
            <Button size="sm" icon={PenLine} onClick={() => setEditingDetails(true)}>
              Edit details
            </Button>
          )}
          {entry.transcript && (
            <Button size="sm" icon={Copy} onClick={() => void handleCopyTranscript()}>
              Copy transcript
            </Button>
          )}
          <SubtitleDownloadButton entry={entry} variant="toolbar" />
          {isOwner && (
            <Button size="sm" icon={FolderInput} onClick={() => setMoving(true)}>
              Move
            </Button>
          )}
          {canArchive && (
            <Button
              size="sm"
              icon={entry.archived ? RotateCcw : Archive}
              loading={archiving}
              onClick={() => void handleArchive(!entry.archived)}
            >
              {entry.archived ? 'Unarchive' : 'Archive'}
            </Button>
          )}
          {canDelete && (
            <Button
              size="sm"
              icon={Trash2}
              onClick={() => onDelete(entry)}
              className="text-danger-700 hover:bg-danger-50"
            >
              Delete
            </Button>
          )}
        </div>
      </header>

      {entry.error_message && (
        <Notice tone={entry.status === 'ERROR' ? 'error' : 'info'}>{entry.error_message}</Notice>
      )}
      {processing && (
        <p className="flex items-center gap-2 text-sm text-gray-500" role="status">
          <Loader2 className="h-4 w-4 animate-spin" />
          {entry.status === 'NEW' ? 'Waiting to be processed.' : 'Transcribing.'} This page updates
          by itself.
        </p>
      )}

      {!wide && tabBar}
      <div className="lg:grid lg:grid-cols-5 lg:gap-6">
        <section
          aria-label={wide ? 'Transcript' : undefined}
          role={wide ? undefined : 'tabpanel'}
          id={wide ? undefined : 'entry-panel-transcript'}
          aria-labelledby={wide ? undefined : 'entry-tab-transcript'}
          hidden={!transcriptShown}
          className={`${
            transcriptShown ? 'flex' : 'hidden'
          } ${PANEL_HEIGHT} flex-col overflow-hidden rounded-card border border-gray-200 bg-white lg:col-span-3`}
        >
          <TranscriptView
            entry={entry}
            canEdit={canEdit}
            startEditing={editTranscript}
            onTranscriptChanged={handleTranscriptChanged}
            leaveGuardRef={leaveGuardRef}
          />
        </section>

        <section
          hidden={!sideShown}
          className={`${sideShown ? 'flex' : 'hidden'} ${
            wide || shown === 'chat' ? PANEL_HEIGHT : ''
          } flex-col overflow-hidden rounded-card border border-gray-200 bg-white lg:col-span-2`}
        >
          {wide && tabBar}
          {sidePanel('chat', <ChatPanel entry={entry} />, false)}
          {sidePanel(
            'summary',
            <SummaryPanel
              entry={entry}
              canEdit={rolePerms.canEdit}
              onSummarized={(summary, model) => {
                const current = entryRef.current;
                if (current) show({ ...current, summary, summary_model: model });
              }}
            />,
          )}
          {sidePanel(
            'details',
            <DetailsPanel
              entry={entry}
              projects={projects}
              onEdit={canEdit ? () => setEditingDetails(true) : undefined}
            />,
          )}
          {sidePanel('history', <HistoryPanel entryId={entry.id} version={entry.updated_at} />)}
        </section>
      </div>

      {editingDetails && (
        <EntryMetadataModal
          entry={entry}
          isOpen={editingDetails}
          onClose={() => setEditingDetails(false)}
          onSaved={handleSaved}
        />
      )}
      {moving && (
        <MoveToProjectModal
          entry={entry}
          projects={projects}
          isOpen={moving}
          onClose={() => setMoving(false)}
          onMove={handleMove}
        />
      )}
    </div>
  );
};

const BackButton: React.FC<{ label: string; onBack: () => void }> = ({ label, onBack }) => (
  <button
    type="button"
    onClick={onBack}
    className="inline-flex min-h-10 items-center gap-1.5 rounded-control px-2 text-sm font-medium text-gray-600 hover:bg-gray-100 hover:text-gray-900 focus:outline-none focus-visible:ring-2 focus-visible:ring-primary-500 sm:min-h-8"
  >
    <ArrowLeft className="h-4 w-4" />
    {label}
  </button>
);

const Notice: React.FC<{ tone?: 'error' | 'info'; children: React.ReactNode }> = ({
  tone = 'error',
  children,
}) => (
  <div
    role={tone === 'error' ? 'alert' : undefined}
    className={`flex items-start gap-2 rounded-card border px-3 py-2 text-sm ${
      tone === 'error'
        ? 'border-danger-200 bg-danger-50 text-danger-700'
        : 'border-primary-200 bg-primary-50 text-primary-700'
    }`}
  >
    <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
    <span>{children}</span>
  </div>
);
