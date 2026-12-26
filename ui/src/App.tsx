import { lazy, Suspense, useState, useEffect, useCallback, useRef } from 'react';
import axios from 'axios';
import { AppHeader } from './components/AppHeader';
import { EntryList } from './components/EntryList';
import { Login } from './components/Login';
import { Sidebar } from './components/Sidebar';
import { ProjectAccessRequest } from './components/ProjectAccessRequest';
import { ToastProvider } from './components/ui/Toast';
import { useToast } from './hooks/useToast';
import { entryApi, projectApi } from './services/api';
import { useAuth } from './context/AuthContext';
import { can, canAnywhere } from './utils/capabilities';
import { ListRoute, Route, isListRoute, useRoute } from './hooks/useRoute';
import type { OpenEntryOptions } from './components/EntryCard';
import type { LeaveGuard } from './components/TranscriptView';
import {
  Entry,
  Project,
  PromptTemplate,
  PromptTemplateCreate,
  PromptTemplateUpdate,
  SystemPrompt,
} from './types';
import 'highlight.js/styles/github.css';

// Dialogs and the less used pages load on first use, which keeps the first download
// small on mobile connections; the markdown renderer only comes with chat and templates.
const EntryForm = lazy(() =>
  import('./components/EntryForm').then((module) => ({ default: module.EntryForm })),
);
const EntryPage = lazy(() =>
  import('./components/EntryPage').then((module) => ({ default: module.EntryPage })),
);
const EntryMetadataModal = lazy(() =>
  import('./components/EntryMetadataModal').then((module) => ({
    default: module.EntryMetadataModal,
  })),
);
const MoveToProjectModal = lazy(() =>
  import('./components/MoveToProjectModal').then((module) => ({
    default: module.MoveToProjectModal,
  })),
);
const SettingsModal = lazy(() =>
  import('./components/SettingsModal').then((module) => ({ default: module.SettingsModal })),
);
const CreateProjectModal = lazy(() =>
  import('./components/CreateProjectModal').then((module) => ({
    default: module.CreateProjectModal,
  })),
);
const ProjectSettingsModal = lazy(() =>
  import('./components/ProjectSettingsModal').then((module) => ({
    default: module.ProjectSettingsModal,
  })),
);
const AdminDashboard = lazy(() =>
  import('./components/AdminDashboard').then((module) => ({ default: module.AdminDashboard })),
);
const PersonalAccessTokenManager = lazy(() =>
  import('./components/PersonalAccessTokenManager').then((module) => ({
    default: module.PersonalAccessTokenManager,
  })),
);
const OAuthConsent = lazy(() =>
  import('./components/OAuthConsent').then((module) => ({ default: module.OAuthConsent })),
);

const ModalLoadingFallback = () => (
  <div
    className="fixed inset-0 z-50 flex items-center justify-center bg-black/30 p-4"
    role="status"
  >
    <div className="rounded-lg bg-white px-4 py-3 text-sm font-medium text-gray-600 shadow-lg">
      Loading...
    </div>
  </div>
);

const PageLoadingFallback = () => (
  <div className="py-12 text-center" role="status">
    <div className="mx-auto h-8 w-8 animate-spin rounded-full border-b-2 border-primary-600"></div>
    <p className="mt-2 text-gray-500">Loading...</p>
  </div>
);

// How long a deleted entry can be brought back before the API call is made.
const UNDO_DELETE_MS = 6000;

// The API's order: newest first, ties by id.
const listsBefore = (left: Entry, right: Entry) =>
  left.created_at === right.created_at ? left.id > right.id : left.created_at > right.created_at;

const insertInOrder = (entries: Entry[], entry: Entry) => {
  const rest = entries.filter((current) => current.id !== entry.id);
  const index = rest.findIndex((current) => listsBefore(entry, current));
  return index === -1 ? [...rest, entry] : [...rest.slice(0, index), entry, ...rest.slice(index)];
};

// Identifies one list of entries: the view, the archive filter and the search.
const listKeyOf = (view: Route, archived: boolean, search: string) =>
  `${JSON.stringify(view)}|${archived ? 'archived' : 'active'}|${search}`;

// Runs task after every task queued before it on the same turn, failed ones too.
const inTurn = <T,>(turn: { current: Promise<unknown> }, task: () => Promise<T>): Promise<T> => {
  const run = turn.current.then(task, task);
  turn.current = run.catch(() => undefined);
  return run;
};

const quoted = (entry: Entry) => <span className="font-medium">“{entry.title}”</span>;

// A list's name: the entry page's way back and the list's heading.
const listTitleFor = (route: ListRoute, projects: Project[]) =>
  route.kind === 'mine'
    ? 'My entries'
    : route.kind === 'project'
      ? (projects.find((project) => project.id === route.projectId)?.name ?? 'Project')
      : 'All entries';

function App() {
  return (
    <ToastProvider>
      <AppShell />
    </ToastProvider>
  );
}

function AppShell() {
  const { isAuthenticated, isLoading: authLoading, user, mode, mcpEnabled, logout } = useAuth();
  // Mirrors the API: the template configurator and its inactive drafts need
  // templates.manage, so everything below that touches them keys off this flag.
  const isAdmin = can(user, 'templates.manage');
  const canSeeAdmin = can(user, 'admin.view');
  const canAddEntries = (
    ['entries.upload', 'entries.import_url', 'entries.import_transcript'] as const
  ).some((capability) => canAnywhere(user, capability));
  const [entries, setEntries] = useState<Entry[]>([]);
  const [promptTemplates, setPromptTemplates] = useState<PromptTemplate[]>([]);
  const [promptTemplatesLoading, setPromptTemplatesLoading] = useState(false);
  const [promptTemplatesError, setPromptTemplatesError] = useState<string | null>(null);
  const [systemPrompts, setSystemPrompts] = useState<SystemPrompt[]>([]);
  const [systemPromptsLoading, setSystemPromptsLoading] = useState(false);
  const [systemPromptsError, setSystemPromptsError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [page, setPage] = useState(1);
  const [total, setTotal] = useState(0);
  const [isLoadingMore, setIsLoadingMore] = useState(false);
  const [searchQuery, setSearchQuery] = useState('');
  const [autoRefreshEnabled, setAutoRefreshEnabled] = useState(true);
  const [isAddEntryOpen, setIsAddEntryOpen] = useState(false);
  const [isTemplateManagerOpen, setIsTemplateManagerOpen] = useState(false);
  const [metadataEntry, setMetadataEntry] = useState<Entry | null>(null);
  const [movingEntry, setMovingEntry] = useState<Entry | null>(null);
  const [isArchivedView, setIsArchivedView] = useState(false);
  // Set by the transcript editor on an entry page: waits for running saves first.
  // Leaving through the app (go) and through Back/Forward (useRoute) both ask it.
  const leaveGuard = useRef<LeaveGuard | null>(null);
  const { route: view, navigate } = useRoute(leaveGuard);
  // The list an entry page goes back to, kept as it was loaded (pages, scroll position)
  // while the page is open.
  const lastListRoute = useRef<ListRoute>(isListRoute(view) ? view : { kind: 'all' });
  if (isListRoute(view)) lastListRoute.current = view;
  const listScrollY = useRef(0);
  const loadedListKey = useRef<string | null>(null);
  const cameFromEntry = useRef(false);
  // Entries the entry page took out of a list (archived there, say), by id, with
  // that list's key: an undo on the page puts them back.
  const takenOut = useRef(new Map<string, string>());
  const [projects, setProjects] = useState<Project[]>([]);
  // Distinguishes "not a member" from "the project list has not arrived yet".
  const [projectsLoaded, setProjectsLoaded] = useState(false);
  const [isSidebarOpen, setIsSidebarOpen] = useState(false);
  const [isCreateProjectOpen, setIsCreateProjectOpen] = useState(false);
  const [settingsProject, setSettingsProject] = useState<Project | null>(null);
  const toast = useToast();
  // Deleted entries wait out the undo window here before the API call is made, and
  // stay hidden from the list (and its auto-refresh) until that call has settled.
  // deletedFrom is the list it was deleted from, so a failed call restores it there;
  // lists are the lists known to hold it (the server still counts it in their totals);
  // request is the call once it was sent, so it is never sent twice.
  const pendingDeletes = useRef(
    new Map<
      string,
      {
        entry: Entry;
        toastId: string;
        deletedFrom: string;
        lists: Set<string>;
        request?: Promise<void>;
      }
    >(),
  );
  // List reads and deletions take turns. A read never overlaps a deletion, so the
  // pending deletions it subtracts from the server's total are exactly the ones the
  // server still counts (those not sent yet).
  const listTurn = useRef<Promise<unknown>>(Promise.resolve());
  // Undo runs from a toast, after the user may have switched lists: it reads these.
  const listKey = listKeyOf(view, isArchivedView, searchQuery);
  const listKeyRef = useRef(listKey);
  listKeyRef.current = listKey;
  const isArchivedViewRef = useRef(isArchivedView);
  isArchivedViewRef.current = isArchivedView;
  const searchQueryRef = useRef(searchQuery);
  searchQueryRef.current = searchQuery;
  const entriesRef = useRef(entries);
  entriesRef.current = entries;

  const sortPromptTemplates = useCallback(
    (templatesToSort: PromptTemplate[]) =>
      [...templatesToSort].sort(
        (left, right) =>
          left.sort_order - right.sort_order || left.label.localeCompare(right.label),
      ),
    [],
  );

  const fetchEntries = useCallback(
    async (currentPage: number = 1, append: boolean = false) => {
      // The admin view renders its own data; entries are irrelevant there.
      if (!isListRoute(view)) {
        setLoading(false);
        return;
      }

      try {
        const { visible, total: listTotal } = await inTurn(listTurn, async () => {
          const response = await entryApi.getEntries(
            currentPage,
            12,
            searchQuery || undefined,
            isArchivedView,
            view.kind === 'project' ? view.projectId : undefined,
            view.kind === 'mine',
          );
          const key = listKeyOf(view, isArchivedView, searchQuery);
          loadedListKey.current = key;
          const pending = pendingDeletes.current;
          response.entries.forEach((entry) => pending.get(entry.id)?.lists.add(key));
          // Pending deletions on pages loaded before (or not yet) still count there.
          const hidden = [...pending.values()].filter(({ lists }) => lists.has(key)).length;
          return {
            visible: response.entries.filter((entry) => !pending.has(entry.id)),
            total: Math.max(response.total - hidden, 0),
          };
        });

        if (append) {
          // Pages are counted on the server: an entry put back here meanwhile (an
          // undo) pushed the next page's first entry onto the one already shown.
          setEntries((prev) => {
            const shown = new Set(prev.map((entry) => entry.id));
            return [...prev, ...visible.filter((entry) => !shown.has(entry.id))];
          });
        } else {
          setEntries(visible);
        }

        setTotal(listTotal);
      } catch (error) {
        console.error('Failed to fetch entries:', error);
      } finally {
        setLoading(false);
        setIsLoadingMore(false);
      }
    },
    [searchQuery, isArchivedView, view],
  );
  const fetchEntriesRef = useRef(fetchEntries);
  fetchEntriesRef.current = fetchEntries;

  const fetchProjects = useCallback(async () => {
    try {
      setProjects(await projectApi.list());
    } catch (e) {
      console.error('Failed to fetch projects:', e);
    } finally {
      setProjectsLoaded(true);
    }
  }, []);

  const fetchPromptTemplates = useCallback(async () => {
    setPromptTemplatesLoading(true);
    setPromptTemplatesError(null);

    try {
      const templates = await entryApi.getPromptTemplates(false);
      setPromptTemplates(sortPromptTemplates(templates));
    } catch (error) {
      console.error('Failed to fetch prompt templates:', error);
      setPromptTemplatesError('Failed to load prompt templates.');
    } finally {
      setPromptTemplatesLoading(false);
    }
  }, [sortPromptTemplates]);

  const fetchSystemPrompts = useCallback(async () => {
    setSystemPromptsLoading(true);
    setSystemPromptsError(null);

    try {
      setSystemPrompts(await entryApi.getSystemPrompts());
    } catch (error) {
      console.error('Failed to fetch system prompts:', error);
      setSystemPromptsError('Failed to load system prompts.');
    } finally {
      setSystemPromptsLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!isAuthenticated) return;
    if (view.kind === 'entry') {
      cameFromEntry.current = true;
      return;
    }
    const back = cameFromEntry.current;
    cameFromEntry.current = false;
    // Back from an entry page to the list it came from: as it was, refreshed in place.
    if (back && listKeyOf(view, isArchivedView, searchQuery) === loadedListKey.current) {
      window.requestAnimationFrame(() => window.scrollTo(0, listScrollY.current));
      if (page === 1) fetchEntries(1, false);
      return;
    }
    // Another list or search starts at the top: the search box in the sticky header
    // may be used far down a long list.
    window.scrollTo(0, 0);
    setLoading(true);
    setPage(1);
    setAutoRefreshEnabled(!isArchivedView && !searchQuery);
    fetchEntries(1, false);
    // page only matters on the way back; a new page loads through handleLoadMore.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchQuery, isAuthenticated, fetchEntries, isArchivedView, view]);

  useEffect(() => {
    // Only the configurator needs the full list; the chat panel fetches the
    // active templates itself, so non-admins never make this call.
    if (isAuthenticated && isAdmin) {
      fetchPromptTemplates();
      fetchSystemPrompts();
    }
  }, [isAuthenticated, isAdmin, fetchPromptTemplates, fetchSystemPrompts]);

  useEffect(() => {
    if (isAuthenticated) {
      fetchProjects();
    }
  }, [isAuthenticated, fetchProjects]);

  useEffect(() => {
    if (isAuthenticated && autoRefreshEnabled && page === 1 && !searchQuery && !isArchivedView) {
      const interval = setInterval(() => {
        fetchEntries(1, false);
      }, 10000);
      return () => clearInterval(interval);
    }
  }, [isAuthenticated, autoRefreshEnabled, page, searchQuery, fetchEntries, isArchivedView]);

  const handleEntryCreated = (newEntry: Entry) => {
    // 'all' and 'mine' always show the creator's new entry; a project view
    // only does when the entry was created into that project. Added from another
    // page (the header's button is everywhere), it goes into the list kept for the way back.
    const list = lastListRoute.current;
    const matchesView = list.kind !== 'project' || newEntry.project_id === list.projectId;
    if (!isArchivedView && matchesView) {
      setEntries((prev) => [newEntry, ...prev]);
      setTotal((prev) => prev + 1);
    }
    setIsAddEntryOpen(false);
    if (!isListRoute(view)) {
      toast.show({
        message: <>Added {quoted(newEntry)}</>,
        action: {
          label: 'Open',
          onAction: () => void go({ kind: 'entry', entryId: newEntry.id }),
        },
      });
    }
  };

  // Resolves false when the transcript editor kept the user on the page.
  const go = async (next: Route): Promise<boolean> => {
    if (leaveGuard.current && !(await leaveGuard.current())) return false;
    navigate(next);
    return true;
  };

  const handleOpenEntry = (entry: Entry, options: OpenEntryOptions = {}) => {
    listScrollY.current = window.scrollY;
    navigate({ kind: 'entry', entryId: entry.id, ...options });
  };

  // The entry page changed an entry: the list it returns to shows the change.
  const handleEntryChanged = (updated: Entry) => {
    const list = lastListRoute.current;
    const key = listKeyOf(list, isArchivedViewRef.current, searchQueryRef.current);
    const listed = entriesRef.current.some((entry) => entry.id === updated.id);
    if (!listed && takenOut.current.get(updated.id) !== key) return;
    const fits =
      updated.archived === isArchivedViewRef.current &&
      (list.kind !== 'project' || updated.project_id === list.projectId);
    if (fits) {
      takenOut.current.delete(updated.id);
      setEntries((prev) =>
        listed
          ? prev.map((entry) => (entry.id === updated.id ? updated : entry))
          : insertInOrder(prev, updated),
      );
      if (!listed) setTotal((count) => count + 1);
    } else if (listed) {
      takenOut.current.set(updated.id, key);
      setEntries((prev) => prev.filter((entry) => entry.id !== updated.id));
      setTotal((count) => Math.max(count - 1, 0));
    }
  };

  const handleLogout = async () => {
    // Running transcript saves settle first, and a failed one is not dropped unasked.
    if (leaveGuard.current && !(await leaveGuard.current())) return;
    leaveGuard.current = null;
    // Deletions still in their undo window go through before the session ends.
    const pending = [...pendingDeletes.current.values()];
    await Promise.allSettled(pending.map(({ entry }) => commitDelete(entry.id)));
    pending.forEach(({ toastId }) => toast.dismiss(toastId));
    await logout();
    setEntries([]);
    setPromptTemplates([]);
    setPromptTemplatesError(null);
    setSystemPrompts([]);
    setSystemPromptsError(null);
    setPage(1);
    setSearchQuery('');
    setIsAddEntryOpen(false);
    setIsTemplateManagerOpen(false);
    setIsArchivedView(false);
    // Do not leave the next user standing on a project they cannot see.
    navigate({ kind: 'all' });
    setProjectsLoaded(false);
  };

  // Starts the list over at page 1. Reads refs only, so a toast's callback from an
  // earlier render still reloads the list shown now.
  const reloadFirstPage = () => {
    setPage(1);
    setAutoRefreshEnabled(!isArchivedViewRef.current && !searchQueryRef.current);
    fetchEntriesRef.current(1, false);
  };

  // Puts an entry back after an undo or a failed call. The user may have moved to
  // another list meanwhile; that one is reloaded instead, with the entry in it if it fits.
  const restoreEntry = (entry: Entry, deletedFrom: string) => {
    if (listKeyRef.current !== deletedFrom) {
      reloadFirstPage();
      return;
    }
    const listed = entriesRef.current.some((current) => current.id === entry.id);
    setEntries((prev) => insertInOrder(prev, entry));
    if (!listed) setTotal((prev) => prev + 1);
  };

  // Leaves pendingDeletes within its turn, before the next list read starts.
  const sendDelete = (entryId: string, entry: Entry, deletedFrom: string) =>
    inTurn(listTurn, async () => {
      try {
        await entryApi.deleteEntry(entryId);
      } catch (error) {
        // Already gone is what was asked for.
        if (axios.isAxiosError(error) && error.response?.status === 404) return;
        console.error('Failed to delete entry:', error);
        restoreEntry(entry, deletedFrom);
        toast.show({
          tone: 'error',
          message: <>Could not delete {quoted(entry)}. Please try again.</>,
        });
      } finally {
        pendingDeletes.current.delete(entryId);
      }
    });

  const commitDelete = (entryId: string): Promise<void> => {
    const pending = pendingDeletes.current.get(entryId);
    if (!pending) return Promise.resolve();
    pending.request ??= sendDelete(entryId, pending.entry, pending.deletedFrom);
    return pending.request;
  };

  // fromList: the list a deletion on an entry page returns to.
  const handleDeleteEntry = (entry: Entry, fromList?: string) => {
    if (pendingDeletes.current.has(entry.id)) return;
    // An entry opened from a link may not be in that list: then nothing there changes,
    // and an undo or a failure reloads whatever list is shown instead of adding it.
    const listed = entriesRef.current.some((current) => current.id === entry.id);
    const deletedFrom = listed ? (fromList ?? listKeyRef.current) : `unlisted:${entry.id}`;
    if (listed) {
      setEntries((prev) => prev.filter((e) => e.id !== entry.id));
      setTotal((prev) => Math.max(prev - 1, 0));
    }

    const toastId = toast.show({
      message: <>Deleted {quoted(entry)}</>,
      duration: UNDO_DELETE_MS,
      action: {
        label: 'Undo',
        onAction: () => {
          const pending = pendingDeletes.current.get(entry.id);
          // Too late once the call is on its way.
          if (!pending || pending.request) return;
          pendingDeletes.current.delete(entry.id);
          restoreEntry(entry, deletedFrom);
        },
      },
      onClose: (reason) => {
        if (reason !== 'action') void commitDelete(entry.id);
      },
    });
    pendingDeletes.current.set(entry.id, {
      entry,
      toastId,
      deletedFrom,
      lists: new Set(listed ? [deletedFrom] : []),
    });
  };

  // Deleting on the entry page goes back to the list, where the undo toast waits.
  const handleDeleteFromPage = (entry: Entry) => {
    const back = lastListRoute.current;
    leaveGuard.current = null;
    navigate(back);
    handleDeleteEntry(entry, listKeyOf(back, isArchivedViewRef.current, searchQueryRef.current));
  };

  // A closing tab cannot wait for the undo window: send what is pending right away.
  useEffect(() => {
    const flush = () => {
      pendingDeletes.current.forEach((_, entryId) => entryApi.deleteEntryOnUnload(entryId));
      pendingDeletes.current.clear();
    };
    window.addEventListener('pagehide', flush);
    return () => window.removeEventListener('pagehide', flush);
  }, []);

  const handleLoadMore = () => {
    setIsLoadingMore(true);
    const nextPage = page + 1;
    setPage(nextPage);
    setAutoRefreshEnabled(false);
    fetchEntries(nextPage, true);
  };

  const handleRefresh = reloadFirstPage;

  // The header's search is on every page: elsewhere it goes back to the list first,
  // unless the transcript editor keeps the user on the entry page.
  const handleSearchChange = async (query: string): Promise<boolean> => {
    if (query === searchQueryRef.current) return true;
    if (!isListRoute(view)) {
      if (leaveGuard.current && !(await leaveGuard.current())) return false;
      // In one render with the new search, so the list loads once, from the top,
      // instead of first coming back as it was left.
      navigate(lastListRoute.current);
      setPage(1);
    }
    setSearchQuery(query);
    return true;
  };

  const handleEditMetadata = (entry: Entry) => {
    setMetadataEntry(entry);
  };

  const handleMetadataSaved = (updated: Entry) => {
    setEntries((prev) =>
      prev.map((currentEntry) => (currentEntry.id === updated.id ? updated : currentEntry)),
    );
  };

  const applyArchiveState = (updatedEntry: Entry, changedFrom: string) => {
    if (listKeyRef.current !== changedFrom) {
      reloadFirstPage();
      return;
    }
    const listed = entriesRef.current.some((current) => current.id === updatedEntry.id);
    if (updatedEntry.archived === isArchivedViewRef.current) {
      setEntries((prev) => insertInOrder(prev, updatedEntry));
      if (!listed) setTotal((count) => count + 1);
      return;
    }
    setEntries((prev) => prev.filter((current) => current.id !== updatedEntry.id));
    if (listed) setTotal((count) => Math.max(count - 1, 0));
  };

  // No confirmation: archiving is undone from the toast it shows. An undo passes the
  // list the archive was done in (undoFrom), which may no longer be the one shown.
  const handleToggleArchive = async (entry: Entry, archived: boolean, undoFrom?: string) => {
    const changedFrom = undoFrom ?? listKeyRef.current;
    let updatedEntry: Entry;
    try {
      updatedEntry = await entryApi.setArchived(entry.id, archived);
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
      return;
    }
    applyArchiveState(updatedEntry, changedFrom);
    if (undoFrom !== undefined) return;
    toast.show({
      message: archived ? <>Archived {quoted(entry)}</> : <>Unarchived {quoted(entry)}</>,
      action: {
        label: 'Undo',
        onAction: () => void handleToggleArchive(updatedEntry, !archived, changedFrom),
      },
    });
  };

  const handleMoveToProject = async (entry: Entry, projectId: string | null) => {
    const updatedEntry = await entryApi.moveToProject(entry.id, projectId);

    const matchesView = view.kind !== 'project' || updatedEntry.project_id === view.projectId;
    if (matchesView) {
      setEntries((prev) =>
        prev.map((currentEntry) =>
          currentEntry.id === updatedEntry.id ? updatedEntry : currentEntry,
        ),
      );
    } else {
      setEntries((prev) => prev.filter((currentEntry) => currentEntry.id !== updatedEntry.id));
      setTotal((prev) => Math.max(prev - 1, 0));
    }
  };

  const handleCreatePromptTemplate = async (template: PromptTemplateCreate) => {
    const createdTemplate = await entryApi.createPromptTemplate(template);
    setPromptTemplates((prev) => sortPromptTemplates([...prev, createdTemplate]));
  };

  const handleUpdatePromptTemplate = async (id: string, template: PromptTemplateUpdate) => {
    const updatedTemplate = await entryApi.updatePromptTemplate(id, template);
    setPromptTemplates((prev) =>
      sortPromptTemplates(
        prev.map((currentTemplate) =>
          currentTemplate.id === id ? updatedTemplate : currentTemplate,
        ),
      ),
    );
  };

  const handleDeletePromptTemplate = async (id: string) => {
    await entryApi.deletePromptTemplate(id);
    setPromptTemplates((prev) => prev.filter((template) => template.id !== id));
  };

  const replaceSystemPrompt = (updated: SystemPrompt) => {
    setSystemPrompts((prev) =>
      prev.map((prompt) => (prompt.task === updated.task ? updated : prompt)),
    );
  };

  const handleUpdateSystemPrompt = async (task: string, body: string) => {
    replaceSystemPrompt(await entryApi.updateSystemPrompt(task, body));
  };

  const handleResetSystemPrompt = async (task: string) => {
    replaceSystemPrompt(await entryApi.resetSystemPrompt(task));
  };

  const hasMore = entries.length < total;

  const isForeignProject =
    view.kind === 'project' &&
    projectsLoaded &&
    !projects.some((project) => project.id === view.projectId);

  const handleAccessGranted = useCallback(() => {
    fetchProjects();
    fetchEntries(1, false);
  }, [fetchProjects, fetchEntries]);

  if (authLoading) {
    return <div className="min-h-screen" />;
  }

  if (!isAuthenticated) {
    return <Login />;
  }

  if (view.kind === 'oauth-consent') {
    return (
      <Suspense fallback={<PageLoadingFallback />}>
        <OAuthConsent />
      </Suspense>
    );
  }

  return (
    <div className="min-h-screen bg-gray-50">
      <AppHeader
        user={user}
        isSidebarOpen={isSidebarOpen}
        onToggleSidebar={() => setIsSidebarOpen((open) => !open)}
        searchQuery={searchQuery}
        onSearchChange={handleSearchChange}
        onAdd={canAddEntries ? () => setIsAddEntryOpen(true) : undefined}
        onOpenTokens={() => void go({ kind: 'tokens' })}
        onOpenAdmin={canSeeAdmin ? () => void go({ kind: 'admin' }) : undefined}
        onOpenSettings={isAdmin ? () => setIsTemplateManagerOpen(true) : undefined}
        onLogout={mode !== 'none' ? () => void handleLogout() : undefined}
      />

      <div className="flex">
        {isSidebarOpen && (
          <div
            className="fixed inset-0 z-30 bg-black/30 md:hidden"
            onClick={() => setIsSidebarOpen(false)}
            aria-hidden="true"
          />
        )}
        <aside
          className={`${
            isSidebarOpen ? 'fixed inset-y-0 left-0 z-40 flex' : 'hidden'
          } md:sticky md:top-16 md:z-auto md:flex md:h-[calc(100dvh-4rem)]`}
        >
          <Sidebar
            view={view}
            projects={projects}
            canCreateProject={can(user, 'projects.create')}
            onSelectView={(nextView) => {
              setIsSidebarOpen(false);
              void go(nextView).then((moved) => {
                if (moved) setPage(1);
              });
            }}
            onCreateProject={() => setIsCreateProjectOpen(true)}
            onOpenSettings={(project) => setSettingsProject(project)}
          />
        </aside>
        {/* min-w-0 lets wide tables scroll inside main instead of widening the page */}
        <main className="min-w-0 flex-1 px-3 pb-24 pt-4 sm:px-6 sm:py-6 lg:px-8 lg:py-8">
          {view.kind === 'tokens' && user ? (
            <Suspense fallback={<PageLoadingFallback />}>
              <PersonalAccessTokenManager
                currentUser={user}
                isAdmin={canSeeAdmin}
                mcpEnabled={mcpEnabled}
              />
            </Suspense>
          ) : view.kind === 'admin' ? (
            <Suspense fallback={<PageLoadingFallback />}>
              <AdminDashboard />
            </Suspense>
          ) : view.kind === 'entry' ? (
            <Suspense fallback={<PageLoadingFallback />}>
              <EntryPage
                key={view.entryId}
                entryId={view.entryId}
                initialPanel={view.panel}
                editTranscript={view.editTranscript}
                projects={projects}
                currentUserId={user?.id}
                backLabel={listTitleFor(lastListRoute.current, projects)}
                onBack={() => void go(lastListRoute.current)}
                onDelete={handleDeleteFromPage}
                onEntryChanged={handleEntryChanged}
                leaveGuardRef={leaveGuard}
              />
            </Suspense>
          ) : isForeignProject && view.kind === 'project' ? (
            <ProjectAccessRequest
              projectId={view.projectId}
              onAccessGranted={handleAccessGranted}
            />
          ) : (
            <EntryList
              title={listTitleFor(lastListRoute.current, projects)}
              entries={entries}
              total={total}
              hasMore={hasMore}
              loading={loading}
              isLoadingMore={isLoadingMore}
              isArchivedView={isArchivedView}
              onShowArchived={setIsArchivedView}
              projects={projects}
              currentUserId={user?.id}
              onRefresh={handleRefresh}
              onOpen={handleOpenEntry}
              onDelete={handleDeleteEntry}
              onToggleArchive={handleToggleArchive}
              onEditMetadata={handleEditMetadata}
              onMoveEntry={setMovingEntry}
              onLoadMore={handleLoadMore}
              searchQuery={searchQuery}
              onClearSearch={() => setSearchQuery('')}
              onAdd={canAddEntries ? () => setIsAddEntryOpen(true) : undefined}
            />
          )}
        </main>
      </div>

      <Suspense fallback={<ModalLoadingFallback />}>
        {isCreateProjectOpen && (
          <CreateProjectModal
            isOpen={isCreateProjectOpen}
            onClose={() => setIsCreateProjectOpen(false)}
            onCreated={(project) => {
              setProjects((prev) =>
                [...prev, project].sort((a, b) => a.name.localeCompare(b.name)),
              );
              navigate({ kind: 'project', projectId: project.id });
            }}
          />
        )}

        {settingsProject && (
          <ProjectSettingsModal
            project={settingsProject}
            isOpen={!!settingsProject}
            onClose={() => setSettingsProject(null)}
            onChanged={fetchProjects}
            onDeletedOrLeft={() => {
              setSettingsProject(null);
              navigate({ kind: 'all' });
              fetchProjects();
            }}
          />
        )}

        {isAddEntryOpen && (
          <EntryForm
            projects={projects}
            initialProjectId={view.kind === 'project' ? view.projectId : undefined}
            onEntryCreated={handleEntryCreated}
            onClose={() => setIsAddEntryOpen(false)}
          />
        )}

        {metadataEntry && (
          <EntryMetadataModal
            entry={metadataEntry}
            isOpen={!!metadataEntry}
            onClose={() => setMetadataEntry(null)}
            onSaved={handleMetadataSaved}
          />
        )}

        {movingEntry && (
          <MoveToProjectModal
            entry={movingEntry}
            projects={projects}
            isOpen={!!movingEntry}
            onClose={() => setMovingEntry(null)}
            onMove={handleMoveToProject}
          />
        )}

        {isAdmin && isTemplateManagerOpen && (
          <SettingsModal
            templates={promptTemplates}
            isOpen={isTemplateManagerOpen}
            isLoading={promptTemplatesLoading}
            error={promptTemplatesError}
            onClose={() => setIsTemplateManagerOpen(false)}
            onCreate={handleCreatePromptTemplate}
            onUpdate={handleUpdatePromptTemplate}
            onDelete={handleDeletePromptTemplate}
            systemPrompts={systemPrompts}
            systemPromptsLoading={systemPromptsLoading}
            systemPromptsError={systemPromptsError}
            onUpdateSystemPrompt={handleUpdateSystemPrompt}
            onResetSystemPrompt={handleResetSystemPrompt}
          />
        )}
      </Suspense>
    </div>
  );
}

export default App;
