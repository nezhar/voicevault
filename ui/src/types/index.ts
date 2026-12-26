export type EntryStatus = 'NEW' | 'IN_PROGRESS' | 'READY' | 'COMPLETE' | 'ERROR';
export type SourceType = 'upload' | 'url';

export interface TranscriptWord {
  word: string;
  start: number;
  end: number;
  /** S1, S2, ... when the transcript was diarized (ASR_DIARIZE); absent otherwise */
  speaker?: string;
}

export interface TranscriptSegment {
  text: string;
  start: number;
  end: number;
  /** S1, S2, ... when the transcript was diarized (ASR_DIARIZE); absent otherwise */
  speaker?: string;
}

export interface Entry {
  id: string;
  title: string;
  source_type: SourceType;
  source_url?: string;
  filename?: string;
  status: EntryStatus;
  archived: boolean;
  has_audio: boolean;
  transcript?: string;
  transcript_words?: TranscriptWord[];
  transcript_segments?: TranscriptSegment[];
  // The transcript has manual corrections (see the transcript editor).
  transcript_edited?: boolean;
  summary?: string;
  speakers?: string;
  additional_context?: string;
  language?: string | null;
  // Audio length from the transcript's timestamps; null until transcribed and for pasted text.
  duration_seconds?: number | null;
  error_message?: string;
  project_id?: string | null;
  owner?: { id: string; display_name: string } | null;
  // ASR model asked for (null: the server default) and the provider and model that
  // actually wrote the transcript; the LLM model that wrote the summary.
  asr_model?: string | null;
  transcription_provider?: string | null;
  transcription_model?: string | null;
  summary_model?: string | null;
  created_at: string;
  updated_at: string;
}

/** One editable line of a transcript: a segment, a run of words or, without timestamps, a few sentences. */
export interface TranscriptLine {
  index: number;
  start: number | null;
  end: number | null;
  speaker?: string | null;
  text: string;
  original_text: string;
  edited: boolean;
  edited_at: string | null;
  edited_by: string | null;
}

export interface TranscriptLines {
  timed: boolean;
  edited: boolean;
  lines: TranscriptLine[];
}

export type SubtitleFormat = 'srt';

/** One saved edit of a transcript line (GET /api/entries/{id}/annotations, newest first). */
export interface TranscriptAnnotation {
  id: string;
  line_index: number;
  start: number | null;
  end: number | null;
  original_text: string;
  previous_text: string;
  text: string;
  // False once the entry was retranscribed: kept as memory, no longer applied
  active: boolean;
  created_at: string;
  author: { id: string; display_name: string } | null;
  // What the edit replaced, word by word; an empty side is an insertion or removal
  changes: { from: string; to: string }[];
}

export interface EntryMetadataUpdate {
  title?: string;
  speakers?: string;
  additional_context?: string;
  language?: string | null;
  language_set?: boolean;
  regenerate_transcript?: boolean;
  // Only together with regenerate_transcript; omitted: the server default
  asr_model?: string | null;
}

export interface EntryCreate {
  title: string;
  source_url?: string;
  language?: string | null;
  project_id?: string | null;
  asr_model?: string | null;
}

export interface EntryTranscriptCreate {
  title: string;
  transcript: string;
  language?: string | null;
  project_id?: string | null;
}

export interface EntryList {
  entries: Entry[];
  total: number;
  page: number;
  per_page: number;
  total_pages: number;
  has_next: boolean;
  has_previous: boolean;
}

export interface ChatMessage {
  role: 'user' | 'assistant';
  content: string;
  timestamp?: string;
}

export interface ChatRequest {
  message: string;
  conversation_history?: ChatMessage[];
  // One of GET /api/models' LLM options; omitted: LLM_MODEL
  model?: string | null;
}

export interface ChatResponse {
  message: string;
  timestamp: string;
  // The LLM model that wrote the answer (servers before model selection send none)
  model?: string;
}

// Progress of a chat answered from a long transcript: sections read so far,
// then the answer being written.
export type ChatProgress =
  | { type: 'progress'; stage: 'map'; done: number; total: number }
  | { type: 'progress'; stage: 'reduce' };

export type ChatStreamEvent =
  | ChatProgress
  | ({ type: 'answer' } & ChatResponse)
  | { type: 'error'; detail: string };

export interface SummaryResponse {
  summary: string;
  timestamp: string;
  model?: string;
}

export interface ModelOption {
  id: string;
  label: string;
  description?: string | null;
}

export interface ModelChoice {
  // Used when a request names no model; null for ASR when the worker's provider
  // picks its own default
  default: string | null;
  options: ModelOption[];
}

/** GET /api/models: what a chat or summary (llm) and a transcription (asr) may name. */
export interface ModelsResponse {
  llm: ModelChoice;
  asr: ModelChoice;
}

export interface PromptTemplate {
  id: string;
  label: string;
  preview_text?: string;
  body_markdown: string;
  sort_order: number;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface PromptTemplateCreate {
  label: string;
  preview_text?: string;
  body_markdown: string;
  sort_order?: number;
  is_active?: boolean;
}

export interface PromptTemplateUpdate {
  label?: string;
  preview_text?: string;
  body_markdown?: string;
  sort_order?: number;
  is_active?: boolean;
}

export interface SystemPrompt {
  task: 'chat' | 'summary';
  body: string;
  updated_at: string;
}

export type AuthMode = 'none' | 'token' | 'oidc';

export interface AuthConfig {
  mode: AuthMode;
  /** Whether the PAT-only MCP endpoint (/mcp) is enabled. Absent on older APIs. */
  mcp_enabled?: boolean;
}

export type Capability =
  | 'entries.view'
  | 'entries.upload'
  | 'entries.import_url'
  | 'entries.import_transcript'
  | 'entries.edit'
  | 'entries.delete'
  | 'entries.chat'
  | 'entries.summarize'
  | 'entries.export'
  | 'projects.create'
  | 'projects.manage'
  | 'templates.use'
  | 'templates.manage'
  | 'tokens.create'
  | 'mcp.connect'
  | 'admin.view'
  | 'admin.manage';

export interface CapabilityInfo {
  name: Capability;
  label: string;
  area: string;
  description: string;
  project_scoped: boolean;
  routes: string[];
  tools: string[];
}

export interface User {
  id: string;
  email: string;
  display_name: string;
  is_admin: boolean;
  is_active?: boolean;
  /** Effective capabilities; absent on older APIs (then everything is shown). */
  capabilities?: Capability[];
  /** Capabilities that hold only in single projects, by project id. */
  project_capabilities?: Record<string, Capability[]>;
}

/** Capability names (older tokens may still list a legacy scope). */
export type PATPermission = Capability | string;

export interface PersonalAccessToken {
  id: string;
  name: string;
  token_prefix: string;
  permissions: PATPermission[];
  /** null: every project the owner can reach. */
  project_ids?: string[] | null;
  source?: 'manual' | 'oauth';
  created_at: string;
  expires_at: string | null;
  last_used_at: string | null;
  revoked_at: string | null;
}

export interface PersonalAccessTokenCreated extends PersonalAccessToken {
  token: string;
}

// Omitted fields are left unchanged; expires_at: null removes the expiry.
export interface PersonalAccessTokenUpdate {
  name?: string;
  expires_at?: string | null;
}

export interface PATUser {
  id: string;
  email: string;
  display_name: string;
  is_active: boolean;
}

export interface AdminPersonalAccessToken extends PersonalAccessToken {
  user: PATUser;
}

export type PATStatus = 'active' | 'expired' | 'revoked';

export interface AdminPersonalAccessTokenList {
  tokens: AdminPersonalAccessToken[];
  total: number;
  page: number;
  per_page: number;
  total_pages: number;
}

export interface AdminSystemStats {
  users_total: number;
  users_active_30d: number;
  users_new_30d: number;
  entries_total: number;
  entries_archived: number;
  entries_by_status: Record<string, number>;
  entries_by_source: Record<string, number>;
  storage_bytes_total: number;
  duration_seconds_total: number;
  words_total: number;
  projects_total: number;
  entries_missing_metrics: number;
  // Entries with no owner: inside the totals above, but in no per-user row.
  entries_unassigned: number;
}

export type AdminUserSort =
  | 'entry_count'
  | 'storage_bytes'
  | 'duration_seconds'
  | 'word_count'
  | 'email'
  | 'created_at';

export interface AdminUserStats {
  id: string;
  email: string;
  display_name: string;
  is_admin: boolean;
  is_active?: boolean;
  is_system: boolean;
  created_at: string | null;
  last_login_at: string | null;
  entry_count: number;
  storage_bytes: number;
  duration_seconds: number;
  word_count: number;
  error_count: number;
  project_count: number;
}

export interface AdminUserList {
  total: number;
  users: AdminUserStats[];
}

export type ProjectRole = 'owner' | 'editor' | 'viewer';

export interface Project {
  id: string;
  name: string;
  description?: string | null;
  created_by: string;
  created_at: string;
  updated_at: string;
  my_role: ProjectRole;
  member_count: number;
  entry_count: number;
  pending_request_count?: number;
}

export interface ProjectMember {
  user_id: string;
  email: string;
  display_name: string;
  role: ProjectRole;
}

export interface ProjectGroup {
  group_id: string;
  name: string;
  role: ProjectRole;
  /** null for Everyone, which holds every user. */
  member_count: number | null;
  is_builtin: boolean;
}

export interface ProjectDetail extends Project {
  members: ProjectMember[];
  groups?: ProjectGroup[];
  /** Groups the caller's access comes through; empty for direct members. */
  my_access_via?: string[];
}

/** An MCP client's OAuth sign-in waiting for the user's decision. */
export interface OAuthRequestInfo {
  id: string;
  client_name: string;
  redirect_uri: string;
  requested_capabilities: Capability[];
  expires_at: string;
}

export interface Group {
  id: string;
  name: string;
  description: string | null;
  idp_group: string | null;
  is_builtin: boolean;
  member_count: number | null;
}

export interface GroupMember {
  user_id: string;
  email: string;
  display_name: string;
  source: 'manual' | 'idp';
}

export interface GroupDetail extends Group {
  members: GroupMember[];
}

export interface GroupInput {
  name?: string;
  description?: string | null;
  idp_group?: string | null;
}

export interface Grant {
  capability: Capability;
  project_id: string | null;
  project_name?: string | null;
}

export interface EffectiveGrant extends Grant {
  /** "user", "admin" or a group name. */
  source: string;
}

export interface UserPermissions {
  user_id: string;
  is_admin: boolean;
  capabilities: Capability[];
  project_capabilities: Record<string, Capability[]>;
  grants: EffectiveGrant[];
  groups: string[];
}

export interface ProjectCreate {
  name: string;
  description?: string | null;
}

export interface ProjectUpdate {
  name?: string;
  description?: string | null;
}

export type AccessRequestStatus = 'pending' | 'approved' | 'denied';

export interface ProjectOwner {
  display_name: string;
  email: string;
}

export interface ProjectPreview {
  id: string;
  name: string;
  owners: ProjectOwner[];
  my_role: ProjectRole | null;
  request_status: AccessRequestStatus | null;
  request_id: string | null;
  can_request: boolean;
}

export interface AccessRequest {
  id: string;
  project_id: string;
  user_id: string;
  email: string;
  display_name: string;
  status: AccessRequestStatus;
  message: string | null;
  created_at: string;
  decided_at: string | null;
  decided_by_name: string | null;
}

export const roleAtLeast = (role: ProjectRole | undefined, min: ProjectRole): boolean => {
  const order: Record<ProjectRole, number> = { viewer: 0, editor: 1, owner: 2 };
  return role !== undefined && order[role] >= order[min];
};

export interface EntryPermissions {
  canEdit: boolean;
  canDelete: boolean;
}

export const entryPermissions = (
  entry: Entry,
  userId: string | undefined,
  projects: Project[],
): EntryPermissions => {
  const isEntryOwner = !!userId && entry.owner?.id === userId;
  const projectRole = entry.project_id
    ? projects.find((p) => p.id === entry.project_id)?.my_role
    : undefined;
  return {
    canEdit: isEntryOwner || roleAtLeast(projectRole, 'editor'),
    canDelete: isEntryOwner,
  };
};

/** The API accepts line edits once the transcript is ready (see TranscriptLine). */
export const isTranscriptEditable = (entry: Entry): boolean =>
  (entry.status === 'READY' || entry.status === 'COMPLETE') &&
  // An edited transcript stays editable even with every line removed.
  (!!entry.transcript_edited || (!!entry.transcript && entry.transcript.trim().length > 0));

// Single-use upload links (created by the MCP upload_file tool), as seen by
// the public /upload page through the link's own token.
export type UploadLinkState = 'pending' | 'uploading' | 'completed' | 'expired';

export interface UploadLinkInfo {
  id: string;
  state: UploadLinkState;
  title: string | null;
  filename: string | null;
  expected_size_bytes: number | null;
  max_bytes: number;
  expires_at: string;
  entry_id: string | null;
  supported_formats: string[];
}

export interface UploadLinkCompleted {
  status: 'uploaded';
  upload_id: string;
  entry: Entry;
}
