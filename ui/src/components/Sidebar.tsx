import React from 'react';
import {
  FileText,
  User as UserIcon,
  Plus,
  KeyRound,
  Settings,
  FolderOpen,
  Link,
  ShieldCheck,
} from 'lucide-react';
import { Project } from '../types';
import { Route, permalinkFor } from '../hooks/useRoute';

// The sidebar's selection and the URL are the same thing.
export type EntryView = Route;

interface SidebarProps {
  view: EntryView;
  projects: Project[];
  isAdmin: boolean;
  /** projects.create; defaults to shown. */
  canCreateProject?: boolean;
  onSelectView: (view: EntryView) => void;
  onCreateProject: () => void;
  onOpenSettings: (project: Project) => void;
}

const itemClass = (active: boolean) =>
  `w-full flex items-center gap-2 rounded-md px-3 py-3 text-sm font-medium transition-colors md:py-2 ${
    active
      ? 'bg-primary-50 text-primary-700'
      : 'text-gray-600 hover:bg-gray-100 hover:text-gray-900'
  }`;

// Shown on hover or keyboard focus where the device can hover; touch screens have
// no hover, so there the buttons stay visible and get a larger tap area.
const projectActionClass =
  'ml-1 rounded p-2.5 text-gray-400 hover:bg-gray-100 hover:text-gray-700 [@media(hover:hover)]:hidden [@media(hover:hover)]:p-1 [@media(hover:hover)]:group-focus-within:block [@media(hover:hover)]:group-hover:block';

export const Sidebar: React.FC<SidebarProps> = ({
  view,
  projects,
  isAdmin,
  canCreateProject = true,
  onSelectView,
  onCreateProject,
  onOpenSettings,
}) => {
  return (
    <nav className="flex h-full w-60 flex-col gap-1 overflow-y-auto border-r border-gray-200 bg-white p-3">
      <button
        onClick={() => onSelectView({ kind: 'all' })}
        className={itemClass(view.kind === 'all')}
      >
        <FileText className="h-4 w-4" />
        All Entries
      </button>
      <button
        onClick={() => onSelectView({ kind: 'mine' })}
        className={itemClass(view.kind === 'mine')}
      >
        <UserIcon className="h-4 w-4" />
        My Entries
      </button>

      <div className="mt-4 px-3 text-xs font-semibold uppercase tracking-wide text-gray-400">
        Projects
      </div>
      {projects.map((project) => {
        const active = view.kind === 'project' && view.projectId === project.id;
        const pending = project.pending_request_count ?? 0;
        const copyLink = () => {
          void navigator.clipboard?.writeText(permalinkFor(project.id));
        };
        return (
          <div key={project.id} className="group flex items-center">
            <button
              onClick={() => onSelectView({ kind: 'project', projectId: project.id })}
              className={`${itemClass(active)} flex-1 min-w-0`}
              title={project.name}
            >
              <FolderOpen className="h-4 w-4 shrink-0" />
              <span className="truncate">{project.name}</span>
              <span className="ml-auto rounded bg-gray-100 px-1.5 py-0.5 text-[10px] uppercase text-gray-500">
                {project.my_role}
              </span>
              {pending > 0 && (
                <span
                  className="ml-1 rounded-full bg-primary-600 px-1.5 py-0.5 text-[10px] font-semibold text-white"
                  aria-label={`${pending} pending access requests`}
                  title={`${pending} pending access requests`}
                >
                  {pending}
                </span>
              )}
            </button>
            <button
              onClick={copyLink}
              className={projectActionClass}
              aria-label={`Copy link to ${project.name}`}
            >
              <Link className="h-4 w-4" />
            </button>
            <button
              onClick={() => onOpenSettings(project)}
              className={projectActionClass}
              aria-label={`Settings for ${project.name}`}
            >
              <Settings className="h-4 w-4" />
            </button>
          </div>
        );
      })}

      {canCreateProject && (
        <button
          onClick={onCreateProject}
          className="mt-1 flex items-center gap-2 rounded-md px-3 py-3 text-sm font-medium text-gray-500 hover:bg-gray-100 hover:text-gray-900 md:py-2"
        >
          <Plus className="h-4 w-4" />
          New Project
        </button>
      )}

      <button
        onClick={() => onSelectView({ kind: 'tokens' })}
        className={`mt-4 ${itemClass(view.kind === 'tokens')}`}
      >
        <KeyRound className="h-4 w-4" />
        API tokens
      </button>

      {isAdmin && (
        <button
          onClick={() => onSelectView({ kind: 'admin' })}
          className={itemClass(view.kind === 'admin')}
        >
          <ShieldCheck className="h-4 w-4" />
          Admin
        </button>
      )}
    </nav>
  );
};
