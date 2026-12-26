import axios from 'axios';
import {
  Entry,
  EntryCreate,
  EntryTranscriptCreate,
  EntryList,
  EntryMetadataUpdate,
  ChatRequest,
  ChatResponse,
  ChatProgress,
  ChatStreamEvent,
  SummaryResponse,
  ModelsResponse,
  PromptTemplate,
  PromptTemplateCreate,
  PromptTemplateUpdate,
  SystemPrompt,
  AuthConfig,
  User,
  Project,
  ProjectDetail,
  ProjectMember,
  ProjectCreate,
  ProjectUpdate,
  ProjectRole,
  ProjectPreview,
  AccessRequest,
  AccessRequestStatus,
  AdminSystemStats,
  AdminUserList,
  AdminUserSort,
  PATPermission,
  PersonalAccessToken,
  AdminPersonalAccessTokenList,
  PATStatus,
  PersonalAccessTokenCreated,
  PersonalAccessTokenUpdate,
  PATUser,
  SubtitleFormat,
  TranscriptAnnotation,
  TranscriptLine,
  TranscriptLines,
  Capability,
  CapabilityInfo,
  OAuthRequestInfo,
  Group,
  GroupDetail,
  GroupInput,
  Grant,
  ProjectGroup,
  UserPermissions,
} from '../types';
import { filenameFromContentDisposition } from '../utils/download';

const api = axios.create({
  baseURL: '/api',
  withCredentials: true,
  headers: {
    'Content-Type': 'application/json',
  },
});

// Add request interceptor to include auth token
api.interceptors.request.use((config) => {
  const token = localStorage.getItem('auth_token');
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

const signOutOnUnauthorized = (url: string) => {
  if (!url.includes('/auth/login') && !url.includes('/auth/me')) {
    localStorage.removeItem('auth_token');
    window.dispatchEvent(new Event('voicevault:unauthorized'));
  }
};

// Add response interceptor to handle auth errors
api.interceptors.response.use(
  (response) => response,
  (error) => {
    if (error.response?.status === 401) {
      signOutOnUnauthorized(error.config?.url ?? '');
    }
    return Promise.reject(error);
  },
);

// Reads `data: {json}` server-sent events until the answer or an error.
// fetch, not axios: axios only hands over the body once it is complete.
const readChatStream = async (
  response: Response,
  onProgress: (progress: ChatProgress) => void,
): Promise<ChatResponse> => {
  if (!response.body) {
    throw new Error('Chat stream has no body');
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  for (;;) {
    const { done, value } = await reader.read();
    buffer += decoder.decode(value, { stream: !done });
    let end;
    while ((end = buffer.indexOf('\n\n')) !== -1) {
      const block = buffer.slice(0, end);
      buffer = buffer.slice(end + 2);
      const data = block
        .split('\n')
        .filter((line) => line.startsWith('data: '))
        .map((line) => line.slice(6))
        .join('\n');
      if (!data) continue; // keep-alive comment
      const event = JSON.parse(data) as ChatStreamEvent;
      if (event.type === 'progress') {
        onProgress(event);
      } else if (event.type === 'answer') {
        reader.cancel().catch(() => undefined);
        return { message: event.message, timestamp: event.timestamp, model: event.model };
      } else {
        throw new Error(event.detail);
      }
    }
    if (done) {
      throw new Error('Chat stream ended without an answer');
    }
  }
};

export const entryApi = {
  // Get all entries
  getEntries: async (
    page: number = 1,
    per_page: number = 12,
    search?: string,
    archived: boolean = false,
    projectId?: string, // UUID or the literal 'none' (private only)
    ownerOnly: boolean = false,
  ): Promise<EntryList> => {
    const params = new URLSearchParams({
      page: page.toString(),
      per_page: per_page.toString(),
      archived: String(archived),
    });
    if (search) params.append('search', search);
    if (projectId) params.append('project_id', projectId);
    if (ownerOnly) params.append('owner', 'me');
    const response = await api.get(`/entries/?${params.toString()}`);
    return response.data;
  },

  // Get single entry
  getEntry: async (id: string): Promise<Entry> => {
    const response = await api.get(`/entries/${id}`);
    return response.data;
  },

  // Create entry from URL
  createFromUrl: async (data: EntryCreate): Promise<Entry> => {
    const response = await api.post('/entries/url', data);
    return response.data;
  },

  // Upload file
  uploadFile: async (
    title: string,
    file: File,
    language?: string | null,
    projectId?: string | null,
    asrModel?: string | null,
  ): Promise<Entry> => {
    const formData = new FormData();
    formData.append('title', title);
    formData.append('file', file);
    if (language) {
      formData.append('language', language);
    }
    if (projectId) {
      formData.append('project_id', projectId);
    }
    if (asrModel) {
      formData.append('asr_model', asrModel);
    }

    const response = await api.post('/entries/upload', formData, {
      headers: {
        'Content-Type': 'multipart/form-data',
      },
    });
    return response.data;
  },

  // Move an entry into a project (or back to private with null)
  moveToProject: async (id: string, projectId: string | null): Promise<Entry> => {
    const response = await api.put(`/entries/${id}/project`, { project_id: projectId });
    return response.data;
  },

  // Create entry from transcript
  createFromTranscript: async (data: EntryTranscriptCreate): Promise<Entry> => {
    const response = await api.post('/entries/transcript', data);
    return response.data;
  },

  // Delete entry
  deleteEntry: async (id: string): Promise<void> => {
    await api.delete(`/entries/${id}`);
  },

  // A deletion still waiting for its undo window when the page goes away. A keepalive
  // fetch outlives the page, which an axios request does not.
  deleteEntryOnUnload: (id: string): void => {
    const token = localStorage.getItem('auth_token');
    void fetch(`/api/entries/${id}`, {
      method: 'DELETE',
      credentials: 'include',
      keepalive: true,
      headers: token ? { Authorization: `Bearer ${token}` } : undefined,
    }).catch(() => undefined);
  },

  // Archive or unarchive entry
  setArchived: async (id: string, archived: boolean): Promise<Entry> => {
    const response = await api.put(`/entries/${id}/archive`, { archived });
    return response.data;
  },

  // Update custom metadata (speakers + additional context)
  updateMetadata: async (id: string, data: EntryMetadataUpdate): Promise<Entry> => {
    const response = await api.put(`/entries/${id}/metadata`, data);
    return response.data;
  },

  // Prompt templates
  getPromptTemplates: async (activeOnly: boolean = false): Promise<PromptTemplate[]> => {
    const response = await api.get('/prompt-templates/', {
      params: {
        active_only: activeOnly,
      },
    });
    return response.data;
  },

  createPromptTemplate: async (data: PromptTemplateCreate): Promise<PromptTemplate> => {
    const response = await api.post('/prompt-templates/', data);
    return response.data;
  },

  updatePromptTemplate: async (id: string, data: PromptTemplateUpdate): Promise<PromptTemplate> => {
    const response = await api.put(`/prompt-templates/${id}`, data);
    return response.data;
  },

  deletePromptTemplate: async (id: string): Promise<void> => {
    await api.delete(`/prompt-templates/${id}`);
  },

  // System prompts (templates.manage)
  getSystemPrompts: async (): Promise<SystemPrompt[]> => {
    const response = await api.get('/system-prompts/');
    return response.data;
  },

  updateSystemPrompt: async (task: string, body: string): Promise<SystemPrompt> => {
    const response = await api.put(`/system-prompts/${task}`, { body });
    return response.data;
  },

  resetSystemPrompt: async (task: string): Promise<SystemPrompt> => {
    const response = await api.post(`/system-prompts/${task}/reset`);
    return response.data;
  },

  // Chat with entry; onProgress follows a long transcript being read section by section
  chatWithEntry: async (
    id: string,
    data: ChatRequest,
    onProgress: (progress: ChatProgress) => void = () => undefined,
    signal?: AbortSignal,
  ): Promise<ChatResponse> => {
    const url = `/api/entries/${id}/chat`;
    const headers: Record<string, string> = {
      'Content-Type': 'application/json',
      Accept: 'text/event-stream',
    };
    const token = localStorage.getItem('auth_token');
    if (token) {
      headers.Authorization = `Bearer ${token}`;
    }
    const response = await fetch(url, {
      method: 'POST',
      credentials: 'include',
      headers,
      body: JSON.stringify(data),
      signal,
    });
    if (response.status === 401) {
      signOutOnUnauthorized(url);
    }
    if (!response.ok) {
      const body = await response.json().catch(() => null);
      const detail = typeof body?.detail === 'string' ? body.detail : null;
      throw new Error(detail ?? `Chat failed with HTTP ${response.status}`);
    }
    if (!response.headers.get('content-type')?.includes('text/event-stream')) {
      return response.json();
    }
    return readChatStream(response, onProgress);
  },

  // The transcript as editable lines.
  getTranscriptLines: async (id: string): Promise<TranscriptLines> => {
    const response = await api.get(`/entries/${id}/transcript/lines`);
    return response.data;
  },

  // Replace one line's text. With `expectedText` the server refuses (409) a
  // line that someone else changed since it was loaded.
  editTranscriptLine: async (
    id: string,
    index: number,
    text: string,
    expectedText?: string,
  ): Promise<TranscriptLine> => {
    const response = await api.put(`/entries/${id}/transcript/lines/${index}`, {
      text,
      expected_text: expectedText,
    });
    return response.data;
  },

  // Every saved edit of the transcript, newest first
  getAnnotations: async (id: string): Promise<TranscriptAnnotation[]> => {
    const response = await api.get(`/entries/${id}/annotations`);
    return response.data;
  },

  // Generate summary
  generateSummary: async (id: string, model?: string | null): Promise<SummaryResponse> => {
    const response = await api.post(`/entries/${id}/summary`, model ? { model } : undefined);
    return response.data;
  },

  // Fetch the entry's audio as a Blob URL for playback in <audio>.
  // Returns both the URL (to set as src) and the Blob (in case the caller
  // wants to download). Caller is responsible for revoking the URL.
  getAudioBlobUrl: async (id: string): Promise<{ url: string; blob: Blob }> => {
    const response = await api.get(`/entries/${id}/audio`, {
      responseType: 'blob',
    });
    const blob = response.data as Blob;
    return { url: URL.createObjectURL(blob), blob };
  },

  // Fetch the transcript as a subtitle file built from the ASR timestamps.
  // Goes through axios (not a plain link) so the bearer token is sent.
  downloadSubtitles: async (
    id: string,
    format: SubtitleFormat = 'srt',
  ): Promise<{ blob: Blob; filename: string }> => {
    let response;
    try {
      response = await api.get(`/entries/${id}/subtitles`, {
        params: { format },
        responseType: 'blob',
      });
    } catch (err) {
      // Error bodies arrive as a Blob too; decode them so callers can read
      // the server's `detail` like any other API error.
      if (axios.isAxiosError(err) && err.response?.data instanceof Blob) {
        try {
          err.response.data = JSON.parse(await err.response.data.text());
        } catch {
          // Not JSON - leave the body as is.
        }
      }
      throw err;
    }
    const filename =
      filenameFromContentDisposition(response.headers['content-disposition']) ??
      `transcript.${format}`;
    return { blob: response.data as Blob, filename };
  },
};

export const authApi = {
  login: async (token: string): Promise<{ message: string; token: string }> => {
    const response = await api.post('/auth/login', { token });
    return response.data;
  },

  verify: async (token: string): Promise<{ valid: boolean; message: string }> => {
    const response = await api.post('/auth/verify', { token });
    return response.data;
  },

  getConfig: async (): Promise<AuthConfig> => {
    const response = await api.get('/auth/config');
    return response.data;
  },

  me: async (): Promise<User> => {
    const response = await api.get('/auth/me');
    return response.data;
  },

  logout: async (): Promise<void> => {
    await api.post('/auth/logout');
  },

  listPATs: async (): Promise<PersonalAccessToken[]> => {
    const response = await api.get('/auth/pats');
    return response.data;
  },

  createPAT: async (data: {
    name: string;
    permissions: PATPermission[];
    expires_at: string | null;
    project_ids?: string[] | null;
  }): Promise<PersonalAccessTokenCreated> => {
    const response = await api.post('/auth/pats', data);
    return response.data;
  },

  updatePAT: async (
    id: string,
    changes: PersonalAccessTokenUpdate,
  ): Promise<PersonalAccessToken> => {
    const response = await api.patch(`/auth/pats/${id}`, changes);
    return response.data;
  },

  revokePAT: async (id: string): Promise<void> => {
    await api.delete(`/auth/pats/${id}`);
  },
};

export const projectApi = {
  list: async (): Promise<Project[]> => {
    const response = await api.get('/projects/');
    return response.data;
  },

  get: async (id: string): Promise<ProjectDetail> => {
    const response = await api.get(`/projects/${id}`);
    return response.data;
  },

  preview: async (id: string): Promise<ProjectPreview> => {
    const response = await api.get(`/projects/${id}/preview`);
    return response.data;
  },

  requestAccess: async (id: string, message?: string): Promise<AccessRequest> => {
    const response = await api.post(`/projects/${id}/access-requests`, {
      message: message || null,
    });
    return response.data;
  },

  cancelRequest: async (id: string, requestId: string): Promise<void> => {
    await api.delete(`/projects/${id}/access-requests/${requestId}`);
  },

  listAccessRequests: async (
    id: string,
    status: AccessRequestStatus | 'all' = 'pending',
  ): Promise<AccessRequest[]> => {
    const response = await api.get(`/projects/${id}/access-requests`, {
      params: { status },
    });
    return response.data;
  },

  approveRequest: async (
    id: string,
    requestId: string,
    role: ProjectRole,
  ): Promise<AccessRequest> => {
    const response = await api.post(`/projects/${id}/access-requests/${requestId}/approve`, {
      role,
    });
    return response.data;
  },

  denyRequest: async (id: string, requestId: string): Promise<AccessRequest> => {
    const response = await api.post(`/projects/${id}/access-requests/${requestId}/deny`);
    return response.data;
  },

  create: async (data: ProjectCreate): Promise<Project> => {
    const response = await api.post('/projects/', data);
    return response.data;
  },

  update: async (id: string, data: ProjectUpdate): Promise<Project> => {
    const response = await api.put(`/projects/${id}`, data);
    return response.data;
  },

  remove: async (id: string): Promise<void> => {
    await api.delete(`/projects/${id}`);
  },

  addMember: async (id: string, email: string, role: ProjectRole): Promise<ProjectMember> => {
    const response = await api.post(`/projects/${id}/members`, { email, role });
    return response.data;
  },

  updateMember: async (id: string, userId: string, role: ProjectRole): Promise<ProjectMember> => {
    const response = await api.put(`/projects/${id}/members/${userId}`, { role });
    return response.data;
  },

  removeMember: async (id: string, userId: string): Promise<void> => {
    await api.delete(`/projects/${id}/members/${userId}`);
  },

  addGroup: async (id: string, groupId: string, role: ProjectRole): Promise<ProjectGroup> => {
    const response = await api.post(`/projects/${id}/groups`, { group_id: groupId, role });
    return response.data;
  },

  updateGroup: async (id: string, groupId: string, role: ProjectRole): Promise<ProjectGroup> => {
    const response = await api.put(`/projects/${id}/groups/${groupId}`, { role });
    return response.data;
  },

  removeGroup: async (id: string, groupId: string): Promise<void> => {
    await api.delete(`/projects/${id}/groups/${groupId}`);
  },

  /** Groups an owner can share a project with. */
  searchGroups: async (search: string): Promise<Group[]> => {
    const response = await api.get('/groups/', { params: { search: search || undefined } });
    return response.data;
  },
};

export const oauthApi = {
  getRequest: async (id: string): Promise<OAuthRequestInfo> => {
    const response = await api.get(`/oauth/requests/${id}`);
    return response.data;
  },

  approve: async (
    id: string,
    data: { permissions: Capability[]; project_ids: string[] | null },
  ): Promise<{ redirect_to: string }> => {
    const response = await api.post(`/oauth/requests/${id}/approve`, data);
    return response.data;
  },

  deny: async (id: string): Promise<{ redirect_to: string }> => {
    const response = await api.post(`/oauth/requests/${id}/deny`);
    return response.data;
  },
};

export const modelApi = {
  // The LLM and ASR models a request may name (LLM_MODELS / ASR_MODELS), with defaults
  list: async (): Promise<ModelsResponse> => {
    const response = await api.get('/models');
    return response.data;
  },
};

export const capabilityApi = {
  list: async (): Promise<CapabilityInfo[]> => {
    const response = await api.get('/capabilities');
    return response.data;
  },
};

export const adminApi = {
  getStats: async (): Promise<AdminSystemStats> => {
    const response = await api.get('/admin/stats');
    return response.data;
  },

  getUsers: async (
    skip: number = 0,
    limit: number = 50,
    sort: AdminUserSort = 'storage_bytes',
    order: 'asc' | 'desc' = 'desc',
  ): Promise<AdminUserList> => {
    const response = await api.get('/admin/users', {
      params: { skip, limit, sort, order },
    });
    return response.data;
  },

  setUserActive: async (id: string, isActive: boolean): Promise<User> => {
    const response = await api.patch(`/admin/users/${id}/active`, { is_active: isActive });
    return response.data;
  },

  getPATUsers: async (search: string): Promise<PATUser[]> => {
    const response = await api.get('/admin/pat-users', { params: { search } });
    return response.data;
  },

  getPATs: async (filters: {
    userId?: string;
    name?: string;
    status?: PATStatus;
    page?: number;
    perPage?: number;
  }): Promise<AdminPersonalAccessTokenList> => {
    const response = await api.get('/admin/pats', {
      params: {
        user_id: filters.userId,
        name: filters.name,
        status: filters.status,
        page: filters.page ?? 1,
        per_page: filters.perPage ?? 25,
      },
    });
    return response.data;
  },

  revokePAT: async (id: string): Promise<void> => {
    await api.delete(`/admin/pats/${id}`);
  },

  listGroups: async (): Promise<Group[]> => {
    const response = await api.get('/admin/groups');
    return response.data;
  },

  getGroup: async (id: string): Promise<GroupDetail> => {
    const response = await api.get(`/admin/groups/${id}`);
    return response.data;
  },

  createGroup: async (data: GroupInput): Promise<GroupDetail> => {
    const response = await api.post('/admin/groups', data);
    return response.data;
  },

  updateGroup: async (id: string, data: GroupInput): Promise<GroupDetail> => {
    const response = await api.put(`/admin/groups/${id}`, data);
    return response.data;
  },

  deleteGroup: async (id: string): Promise<void> => {
    await api.delete(`/admin/groups/${id}`);
  },

  addGroupMember: async (id: string, email: string): Promise<GroupDetail> => {
    const response = await api.post(`/admin/groups/${id}/members`, { email });
    return response.data;
  },

  removeGroupMember: async (id: string, userId: string): Promise<void> => {
    await api.delete(`/admin/groups/${id}/members/${userId}`);
  },

  getGrants: async (subject: { userId?: string; groupId?: string }): Promise<Grant[]> => {
    const response = await api.get('/admin/grants', {
      params: { user_id: subject.userId, group_id: subject.groupId },
    });
    return response.data;
  },

  setGrants: async (
    subject: { userId?: string; groupId?: string },
    grants: Grant[],
  ): Promise<Grant[]> => {
    const response = await api.put(
      '/admin/grants',
      { grants: grants.map(({ capability, project_id }) => ({ capability, project_id })) },
      { params: { user_id: subject.userId, group_id: subject.groupId } },
    );
    return response.data;
  },

  searchProjects: async (search: string): Promise<{ id: string; name: string }[]> => {
    const response = await api.get('/admin/projects', {
      params: { search: search || undefined },
    });
    return response.data;
  },

  getUserPermissions: async (userId: string): Promise<UserPermissions> => {
    const response = await api.get(`/admin/users/${userId}/effective`);
    return response.data;
  },
};

// Auth helper functions

export const auth = {
  setToken: (token: string) => {
    localStorage.setItem('auth_token', token);
  },

  getToken: () => {
    return localStorage.getItem('auth_token');
  },

  removeToken: () => {
    localStorage.removeItem('auth_token');
  },

  isAuthenticated: () => {
    return !!localStorage.getItem('auth_token');
  },
};

export default api;
