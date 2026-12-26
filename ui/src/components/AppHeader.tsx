import React, { useEffect, useRef, useState } from 'react';
import {
  ChevronDown,
  KeyRound,
  LogOut,
  Menu as MenuIcon,
  Mic,
  Plus,
  Search,
  Settings,
  ShieldCheck,
} from 'lucide-react';

import type { User } from '../types';
import { SearchBar } from './SearchBar';
import { Button, IconButton } from './ui/Button';
import { ActionMenu } from './ui/Menu';

interface AppHeaderProps {
  user: User | null;
  isSidebarOpen: boolean;
  onToggleSidebar: () => void;
  searchQuery: string;
  /** Resolves false when the search was not applied (see SearchBar). */
  onSearchChange: (query: string) => boolean | Promise<boolean>;
  /** Shown to users who may add entries. */
  onAdd?: () => void;
  onOpenTokens: () => void;
  /** Shown to users who may see the admin area. */
  onOpenAdmin?: () => void;
  /** Shown to users who manage prompt templates and system prompts. */
  onOpenSettings?: () => void;
  /** Absent without a login (AUTH_MODE=none). */
  onLogout?: () => void;
}

const initialsOf = (user: User | null) => {
  const words = (user?.display_name || user?.email || '').trim().split(/\s+/).filter(Boolean);
  const letters = words
    .slice(0, 2)
    .map((word) => word[0])
    .join('');
  return letters.toUpperCase() || '?';
};

// "/" anywhere but in a text field, or Ctrl+K / ⌘K, while no dialog is open.
const isSearchShortcut = (event: KeyboardEvent) => {
  if (document.querySelector('[role="dialog"][aria-modal="true"]')) return false;
  if ((event.metaKey || event.ctrlKey) && !event.altKey && event.key.toLowerCase() === 'k') {
    return true;
  }
  if (event.key !== '/' || event.metaKey || event.ctrlKey || event.altKey) return false;
  const target = event.target as HTMLElement | null;
  return !(
    target &&
    (target.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName))
  );
};

/**
 * The bar above every page: the sidebar toggle on phones, the search over the entry
 * lists, the way to add an entry and the user's menu (tokens, admin, settings, log out).
 */
export const AppHeader: React.FC<AppHeaderProps> = ({
  user,
  isSidebarOpen,
  onToggleSidebar,
  searchQuery,
  onSearchChange,
  onAdd,
  onOpenTokens,
  onOpenAdmin,
  onOpenSettings,
  onLogout,
}) => {
  const searchRef = useRef<HTMLInputElement>(null);
  // Phones show the search in place of the other controls, on request.
  const [isSearchOpen, setIsSearchOpen] = useState(false);
  // Remounting the box drops text that was typed but not yet searched for.
  const [searchKey, setSearchKey] = useState(0);
  const searchShown = isSearchOpen || !!searchQuery;

  useEffect(() => {
    if (isSearchOpen) searchRef.current?.focus();
  }, [isSearchOpen]);

  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (!isSearchShortcut(event)) return;
      event.preventDefault();
      setIsSearchOpen(true);
      searchRef.current?.focus();
    };
    document.addEventListener('keydown', handleKeyDown);
    return () => document.removeEventListener('keydown', handleKeyDown);
  }, []);

  const closeSearch = () => {
    setIsSearchOpen(false);
    searchRef.current?.blur();
  };

  // Hidden on phones while the search is shown there.
  const phoneHidden = searchShown ? 'hidden md:flex' : 'flex';

  return (
    <header className="sticky top-0 z-20 border-b border-gray-200 bg-white">
      <div className="flex h-16 items-center gap-2 px-3 sm:gap-3 sm:px-4">
        <div className={`${phoneHidden} min-w-0 items-center gap-2 sm:gap-3`}>
          <IconButton
            icon={MenuIcon}
            label="Toggle sidebar"
            onClick={onToggleSidebar}
            aria-expanded={isSidebarOpen}
            className="text-gray-600 md:hidden"
          />
          <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-control bg-primary-600">
            <Mic className="h-5 w-5 text-white" aria-hidden="true" />
          </div>
          <h1 className="truncate text-lg font-bold text-gray-900">VoiceVault</h1>
        </div>

        <div
          className={`${searchShown ? 'flex' : 'hidden'} min-w-0 flex-1 items-center gap-2 md:ml-6 md:flex md:max-w-xl`}
          role="search"
        >
          <SearchBar
            key={searchKey}
            ref={searchRef}
            value={searchQuery}
            onChange={onSearchChange}
            placeholder="Search entries"
            shortcutHint="/"
            onEscape={closeSearch}
          />
          <Button
            variant="ghost"
            className="md:hidden"
            onClick={() => {
              closeSearch();
              setSearchKey((key) => key + 1);
              if (searchQuery) void onSearchChange('');
            }}
          >
            Cancel
          </Button>
        </div>

        <div className={`${phoneHidden} ml-auto shrink-0 items-center gap-1 sm:gap-2`}>
          <IconButton
            icon={Search}
            label="Search"
            onClick={() => setIsSearchOpen(true)}
            className="text-gray-600 md:hidden"
          />
          {onAdd && (
            <Button
              variant="primary"
              icon={Plus}
              onClick={onAdd}
              aria-label="New entry"
              className="max-sm:w-11 max-sm:px-0"
            >
              <span className="hidden sm:inline">New entry</span>
            </Button>
          )}
          <ActionMenu
            label={`Account${user?.display_name ? `: ${user.display_name}` : ''}`}
            triggerClassName="flex min-h-11 items-center gap-2 rounded-control px-1 text-sm font-medium text-gray-700 hover:bg-gray-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-500 sm:min-h-9 lg:px-2"
            trigger={
              <>
                <span
                  className="flex h-8 w-8 items-center justify-center rounded-full bg-primary-100 text-xs font-semibold text-primary-700"
                  aria-hidden="true"
                >
                  {initialsOf(user)}
                </span>
                <span className="hidden max-w-[10rem] truncate lg:inline">
                  {user?.display_name}
                </span>
                <ChevronDown className="hidden h-4 w-4 text-gray-400 lg:block" aria-hidden="true" />
              </>
            }
            header={
              user && (
                <>
                  <div className="truncate font-medium text-gray-900">{user.display_name}</div>
                  {user.email && <div className="truncate text-xs text-gray-500">{user.email}</div>}
                </>
              )
            }
            items={[
              { label: 'API tokens', icon: KeyRound, onSelect: onOpenTokens },
              onOpenAdmin && { label: 'Admin', icon: ShieldCheck, onSelect: onOpenAdmin },
              onOpenSettings && { label: 'Settings', icon: Settings, onSelect: onOpenSettings },
              'divider',
              onLogout && { label: 'Log out', icon: LogOut, onSelect: onLogout },
            ]}
          />
        </div>
      </div>
    </header>
  );
};
