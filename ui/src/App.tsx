import { useState, useEffect, useCallback } from 'react';
import { Mic, Brain, Zap, LogOut, Plus, Settings, Menu } from 'lucide-react';

import { EntryForm } from './components/EntryForm';
import { EntryList } from './components/EntryList';
import { ChatInterface } from './components/ChatInterface';
import { EntryMetadataModal } from './components/EntryMetadataModal';
import { TranscriptTimestampModal } from './components/TranscriptTimestampModal';
import { MoveToProjectModal } from './components/MoveToProjectModal';
import { Login } from './components/Login';
import { SettingsModal } from './components/SettingsModal';
import { SearchBar } from './components/SearchBar';
import { Sidebar } from './components/Sidebar';
import { CreateProjectModal } from './components/CreateProjectModal';
import { ProjectSettingsModal } from './components/ProjectSettingsModal';
import { ProjectAccessRequest } from './components/ProjectAccessRequest';
import { AdminDashboard } from './components/AdminDashboard';
import { PersonalAccessTokenManager } from './components/PersonalAccessTokenManager';
import { OAuthConsent } from './components/OAuthConsent';
import { entryApi, projectApi } from './services/api';
import { useAuth } from './context/AuthContext';
import { can, canAnywhere } from './utils/capabilities';
import { useRoute } from './hooks/useRoute';
import {
  Entry,
  Project,
  PromptTemplate,
  PromptTemplateCreate,
  PromptTemplateUpdate,
  SystemPrompt,
} from './types';
import 'highlight.js/styles/github.css';

type EntryFilter = 'active' | 'archived';

function App() {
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
  const [selectedEntry, setSelectedEntry] = useState<Entry | null>(null);
  const [page, setPage] = useState(1);
  const [total, setTotal] = useState(0);
  const [isLoadingMore, setIsLoadingMore] = useState(false);
  const [searchQuery, setSearchQuery] = useState('');
  const [autoRefreshEnabled, setAutoRefreshEnabled] = useState(true);
  const [isAddEntryOpen, setIsAddEntryOpen] = useState(false);
  const [isTemplateManagerOpen, setIsTemplateManagerOpen] = useState(false);
  const [metadataEntry, setMetadataEntry] = useState<Entry | null>(null);
  const [timestampEntry, setTimestampEntry] = useState<Entry | null>(null);
  const [movingEntry, setMovingEntry] = useState<Entry | null>(null);
  const [entryFilter, setEntryFilter] = useState<EntryFilter>('active');
  const isArchivedView = entryFilter === 'archived';
  const { route: view, navigate } = useRoute();
  const [projects, setProjects] = useState<Project[]>([]);
  // Distinguishes "not a member" from "the project list has not arrived yet".
  const [projectsLoaded, setProjectsLoaded] = useState(false);
  const [isSidebarOpen, setIsSidebarOpen] = useState(false);
  const [isCreateProjectOpen, setIsCreateProjectOpen] = useState(false);
  const [settingsProject, setSettingsProject] = useState<Project | null>(null);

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
      if (view.kind === 'admin' || view.kind === 'tokens' || view.kind === 'oauth-consent') {
        setLoading(false);
        return;
      }

      try {
        const response = await entryApi.getEntries(
          currentPage,
          12,
          searchQuery || undefined,
          isArchivedView,
          view.kind === 'project' ? view.projectId : undefined,
          view.kind === 'mine',
        );

        if (append) {
          setEntries((prev) => [...prev, ...response.entries]);
        } else {
          setEntries(response.entries);
        }

        setTotal(response.total);
      } catch (error) {
        console.error('Failed to fetch entries:', error);
      } finally {
        setLoading(false);
        setIsLoadingMore(false);
      }
    },
    [searchQuery, isArchivedView, view],
  );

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
    if (isAuthenticated) {
      setLoading(true);
      setPage(1);
      setAutoRefreshEnabled(!isArchivedView && !searchQuery);
      fetchEntries(1, false);
    }
  }, [searchQuery, isAuthenticated, fetchEntries, isArchivedView]);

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
    // only does when the entry was created into that project
    const matchesView = view.kind !== 'project' || newEntry.project_id === view.projectId;
    if (!isArchivedView && matchesView) {
      setEntries((prev) => [newEntry, ...prev]);
      setTotal((prev) => prev + 1);
    }
    setIsAddEntryOpen(false);
  };

  const handleOpenChat = (entry: Entry) => {
    setSelectedEntry(entry);
  };

  const handleCloseChat = () => {
    setSelectedEntry(null);
  };

  const handleLogout = async () => {
    await logout();
    setEntries([]);
    setPromptTemplates([]);
    setPromptTemplatesError(null);
    setSystemPrompts([]);
    setSystemPromptsError(null);
    setSelectedEntry(null);
    setPage(1);
    setSearchQuery('');
    setIsAddEntryOpen(false);
    setIsTemplateManagerOpen(false);
    setEntryFilter('active');
    // Do not leave the next user standing on a project they cannot see.
    navigate({ kind: 'all' });
    setProjectsLoaded(false);
  };

  const handleDeleteEntry = async (entry: Entry) => {
    try {
      await entryApi.deleteEntry(entry.id);
      setEntries((prev) => prev.filter((e) => e.id !== entry.id));
      setTotal((prev) => prev - 1);

      if (selectedEntry?.id === entry.id) {
        setSelectedEntry(null);
      }
    } catch (error) {
      console.error('Failed to delete entry:', error);
      throw error;
    }
  };

  const handleLoadMore = () => {
    setIsLoadingMore(true);
    const nextPage = page + 1;
    setPage(nextPage);
    setAutoRefreshEnabled(false);
    fetchEntries(nextPage, true);
  };

  const handleRefresh = () => {
    setPage(1);
    setAutoRefreshEnabled(!isArchivedView && !searchQuery);
    fetchEntries(1, false);
  };

  const handleSearchChange = (query: string) => {
    setSearchQuery(query);
  };

  const handleFilterChange = (filter: EntryFilter) => {
    setEntryFilter(filter);
  };

  const handleEditMetadata = (entry: Entry) => {
    setMetadataEntry(entry);
  };

  const handleViewTimestamps = (entry: Entry) => {
    setTimestampEntry(entry);
  };

  const handleMetadataSaved = (updated: Entry) => {
    setEntries((prev) =>
      prev.map((currentEntry) => (currentEntry.id === updated.id ? updated : currentEntry)),
    );
    if (selectedEntry?.id === updated.id) {
      setSelectedEntry(updated);
    }
  };

  const handleToggleArchive = async (entry: Entry, archived: boolean) => {
    const updatedEntry = await entryApi.setArchived(entry.id, archived);

    if (updatedEntry.archived === isArchivedView) {
      setEntries((prev) =>
        prev.map((currentEntry) =>
          currentEntry.id === updatedEntry.id ? updatedEntry : currentEntry,
        ),
      );
      return;
    }

    setEntries((prev) => prev.filter((currentEntry) => currentEntry.id !== updatedEntry.id));
    setTotal((prev) => Math.max(prev - 1, 0));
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

    if (selectedEntry?.id === updatedEntry.id) {
      setSelectedEntry(updatedEntry);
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
    return <OAuthConsent />;
  }

  return (
    <div className="min-h-screen bg-gray-50">
      <header className="bg-white border-b border-gray-200">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="flex items-center justify-between h-16">
            <div className="flex items-center space-x-3">
              <button
                onClick={() => setIsSidebarOpen((open) => !open)}
                className="md:hidden rounded-md p-2 text-gray-600 hover:bg-gray-100 hover:text-gray-900"
                aria-label="Toggle sidebar"
              >
                <Menu className="h-5 w-5" />
              </button>
              <div className="flex items-center justify-center w-10 h-10 bg-primary-600 rounded-lg">
                <Mic className="h-6 w-6 text-white" />
              </div>
              <div>
                <h1 className="text-xl font-bold text-gray-900">VoiceVault</h1>
                <p className="text-sm text-gray-500">Enterprise Voice Intelligence</p>
              </div>
            </div>

            <div className="hidden md:flex items-center space-x-6 text-sm text-gray-600">
              <div className="flex items-center space-x-2">
                <Brain className="h-4 w-4 text-primary-600" />
                <span>AI-Powered Analysis</span>
              </div>
              <div className="flex items-center space-x-2">
                <Zap className="h-4 w-4 text-primary-600" />
                <span>Real-time Processing</span>
              </div>
              {mode !== 'none' && (
                <>
                  {user?.display_name && (
                    <span className="font-medium text-gray-900">{user.display_name}</span>
                  )}
                  <button
                    onClick={handleLogout}
                    className="flex items-center space-x-2 text-gray-600 transition-colors hover:text-gray-900"
                    title="Logout"
                  >
                    <LogOut className="h-4 w-4" />
                    <span>Logout</span>
                  </button>
                </>
              )}
            </div>
          </div>
        </div>
      </header>

      <div className="flex">
        <aside
          className={`${
            isSidebarOpen ? 'fixed inset-y-0 left-0 z-40 flex' : 'hidden'
          } md:static md:flex`}
        >
          <Sidebar
            view={view}
            projects={projects}
            isAdmin={canSeeAdmin}
            canCreateProject={can(user, 'projects.create')}
            onSelectView={(nextView) => {
              navigate(nextView);
              setPage(1);
              setIsSidebarOpen(false);
            }}
            onCreateProject={() => setIsCreateProjectOpen(true)}
            onOpenSettings={(project) => setSettingsProject(project)}
          />
        </aside>
        <main className="flex-1 px-4 sm:px-6 lg:px-8 py-8">
          {view.kind === 'tokens' && user ? (
            <PersonalAccessTokenManager
              currentUser={user}
              isAdmin={canSeeAdmin}
              mcpEnabled={mcpEnabled}
            />
          ) : view.kind === 'admin' ? (
            <AdminDashboard />
          ) : isForeignProject && view.kind === 'project' ? (
            <ProjectAccessRequest
              projectId={view.projectId}
              onAccessGranted={handleAccessGranted}
            />
          ) : (
            <div className="space-y-8">
              <div className="flex flex-col gap-3 md:flex-row md:items-center">
                <div className="flex-1">
                  <SearchBar value={searchQuery} onChange={handleSearchChange} />
                </div>
                <div className="inline-flex rounded-lg border border-gray-200 bg-white p-1">
                  <button
                    onClick={() => handleFilterChange('active')}
                    className={`px-3 py-2 rounded-md text-sm font-medium transition-colors ${
                      !isArchivedView
                        ? 'bg-gray-900 text-white'
                        : 'text-gray-600 hover:text-gray-900'
                    }`}
                  >
                    Active
                  </button>
                  <button
                    onClick={() => handleFilterChange('archived')}
                    className={`px-3 py-2 rounded-md text-sm font-medium transition-colors ${
                      isArchivedView
                        ? 'bg-gray-900 text-white'
                        : 'text-gray-600 hover:text-gray-900'
                    }`}
                  >
                    Archived
                  </button>
                </div>
                {canAddEntries && (
                  <button
                    onClick={() => setIsAddEntryOpen(true)}
                    className="inline-flex items-center justify-center gap-2 rounded-lg bg-primary-600 px-4 py-2 font-medium text-white transition-colors hover:bg-primary-700 focus:outline-none focus:ring-2 focus:ring-primary-500 focus:ring-offset-2"
                    aria-label="Add new entry"
                  >
                    <Plus className="h-4 w-4" />
                    Add
                  </button>
                )}
              </div>

              {loading ? (
                <div className="text-center py-12">
                  <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-primary-600 mx-auto"></div>
                  <p className="mt-2 text-gray-500">Loading entries...</p>
                </div>
              ) : (
                <EntryList
                  entries={entries}
                  total={total}
                  hasMore={hasMore}
                  isLoadingMore={isLoadingMore}
                  isArchivedView={isArchivedView}
                  projects={projects}
                  currentUserId={user?.id}
                  onRefresh={handleRefresh}
                  onOpenChat={handleOpenChat}
                  onDelete={handleDeleteEntry}
                  onToggleArchive={handleToggleArchive}
                  onEditMetadata={handleEditMetadata}
                  onViewTimestamps={handleViewTimestamps}
                  onMoveEntry={setMovingEntry}
                  onLoadMore={handleLoadMore}
                  isSearching={!!searchQuery}
                />
              )}
            </div>
          )}
        </main>
      </div>

      {isCreateProjectOpen && (
        <CreateProjectModal
          isOpen={isCreateProjectOpen}
          onClose={() => setIsCreateProjectOpen(false)}
          onCreated={(project) => {
            setProjects((prev) => [...prev, project].sort((a, b) => a.name.localeCompare(b.name)));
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

      {selectedEntry && <ChatInterface entry={selectedEntry} onClose={handleCloseChat} />}

      {metadataEntry && (
        <EntryMetadataModal
          entry={metadataEntry}
          isOpen={!!metadataEntry}
          onClose={() => setMetadataEntry(null)}
          onSaved={handleMetadataSaved}
        />
      )}

      {timestampEntry && (
        <TranscriptTimestampModal
          entry={timestampEntry}
          isOpen={!!timestampEntry}
          onClose={() => setTimestampEntry(null)}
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

      {isAdmin && (
        <>
          <button
            onClick={() => setIsTemplateManagerOpen(true)}
            className="fixed z-30 inline-flex items-center gap-2 rounded-full border border-gray-200 bg-white px-4 py-3 text-sm font-medium text-gray-700 shadow-lg transition-colors hover:bg-gray-50"
            style={{
              left: 'max(1rem, env(safe-area-inset-left))',
              bottom: 'max(1rem, env(safe-area-inset-bottom))',
            }}
            aria-label="Open settings"
          >
            <Settings className="h-4 w-4" />
            <span>Settings</span>
          </button>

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
        </>
      )}
    </div>
  );
}

export default App;
