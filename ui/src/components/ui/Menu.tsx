import { useEffect, useId, useRef, useState } from 'react';
import type { KeyboardEvent, ReactNode } from 'react';
import { MoreHorizontal } from 'lucide-react';
import type { LucideIcon } from 'lucide-react';

import { IconButton } from './Button';

export interface ActionMenuItem {
  label: string;
  icon?: LucideIcon;
  onSelect: () => void;
  tone?: 'default' | 'danger';
  disabled?: boolean;
}

/** An item, a divider between groups, or nothing (for items shown only sometimes). */
export type ActionMenuEntry = ActionMenuItem | 'divider' | false | null | undefined;

export interface ActionMenuProps {
  /** The button's accessible name, e.g. "Actions for Weekly sync". */
  label: string;
  /** The icon of the default trigger, an icon button. */
  icon?: LucideIcon;
  /** Content of a custom trigger button instead, e.g. an avatar with a name. */
  trigger?: ReactNode;
  triggerClassName?: string;
  /** Text above the items, e.g. who is signed in. */
  header?: ReactNode;
  items: ActionMenuEntry[];
  align?: 'left' | 'right';
}

// Drops the falsy entries and the dividers that would separate nothing.
const tidy = (entries: ActionMenuEntry[]): (ActionMenuItem | 'divider')[] => {
  const result: (ActionMenuItem | 'divider')[] = [];
  for (const entry of entries) {
    if (!entry) continue;
    if (entry === 'divider' && (result.length === 0 || result[result.length - 1] === 'divider')) {
      continue;
    }
    result.push(entry);
  }
  if (result[result.length - 1] === 'divider') result.pop();
  return result;
};

const enabledItems = (menu: HTMLElement | null) =>
  Array.from(
    menu?.querySelectorAll<HTMLButtonElement>('[role="menuitem"]:not([aria-disabled="true"])') ??
      [],
  );

/**
 * A button that opens a list of actions, after the WAI-ARIA menu button pattern: the
 * first item (ArrowUp: the last) gets focus, arrows, Home and End move, Escape closes
 * and returns to the button, Tab or a click elsewhere closes. Hand-rolled rather than
 * headlessui's Menu, which would bring headlessui into the first download (the dialogs
 * load it later). Renders nothing when no item is left.
 */
export function ActionMenu({
  label,
  icon = MoreHorizontal,
  trigger,
  triggerClassName = '',
  header,
  items,
  align = 'right',
}: ActionMenuProps) {
  const entries = tidy(items);
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);
  const focusOnOpen = useRef<'first' | 'last'>('first');
  const menuId = useId();

  useEffect(() => {
    if (!open) return;
    const items = enabledItems(menuRef.current);
    (focusOnOpen.current === 'last' ? items[items.length - 1] : items[0])?.focus();
    // Touch screens do not always move focus on a tap elsewhere, so blur alone is not enough.
    const closeOutside = (event: Event) => {
      if (!rootRef.current?.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener('mousedown', closeOutside);
    document.addEventListener('touchstart', closeOutside);
    return () => {
      document.removeEventListener('mousedown', closeOutside);
      document.removeEventListener('touchstart', closeOutside);
    };
  }, [open]);

  if (entries.length === 0) return null;

  const openAt = (where: 'first' | 'last') => {
    focusOnOpen.current = where;
    setOpen(true);
  };

  const close = () => {
    setOpen(false);
    buttonRef.current?.focus();
  };

  const handleButtonKeyDown = (event: KeyboardEvent<HTMLButtonElement>) => {
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      openAt(event.key === 'ArrowUp' ? 'last' : 'first');
    }
  };

  const handleMenuKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const items = enabledItems(menuRef.current);
    const index = items.indexOf(document.activeElement as HTMLButtonElement);
    const focus = (next: number) => {
      event.preventDefault();
      items[(next + items.length) % items.length]?.focus();
    };
    switch (event.key) {
      case 'ArrowDown':
        return focus(index + 1);
      case 'ArrowUp':
        return focus(index < 0 ? -1 : index - 1);
      case 'Home':
        return focus(0);
      case 'End':
        return focus(-1);
      case 'Escape':
        event.preventDefault();
        event.stopPropagation();
        return close();
      case 'Tab':
        // Focus moves on as usual; the menu just goes away.
        return setOpen(false);
    }
  };

  const buttonProps = {
    ref: buttonRef,
    'aria-haspopup': 'menu' as const,
    'aria-expanded': open,
    'aria-controls': open ? menuId : undefined,
    onClick: () => (open ? setOpen(false) : openAt('first')),
    onKeyDown: handleButtonKeyDown,
  };

  return (
    // Open, it stacks above the cards around it, whose own menu buttons sit at z-10.
    <div
      ref={rootRef}
      className={`relative ${open ? 'z-30' : 'z-10'}`}
      onBlur={(event) => {
        if (open && !rootRef.current?.contains(event.relatedTarget as Node | null)) {
          setOpen(false);
        }
      }}
    >
      {trigger ? (
        <button type="button" aria-label={label} className={triggerClassName} {...buttonProps}>
          {trigger}
        </button>
      ) : (
        <IconButton icon={icon} label={label} {...buttonProps} />
      )}
      {open && (
        <div
          ref={menuRef}
          id={menuId}
          role="menu"
          aria-label={label}
          onKeyDown={handleMenuKeyDown}
          className={`absolute ${
            align === 'right' ? 'right-0' : 'left-0'
          } mt-1 w-56 max-w-[calc(100vw-1.5rem)] rounded-card border border-gray-200 bg-white py-1 shadow-lg`}
        >
          {header && (
            <div className="border-b border-gray-100 px-3 pb-2 pt-1 text-sm">{header}</div>
          )}
          {entries.map((entry, index) => {
            if (entry === 'divider') {
              return (
                <div key={`divider-${index}`} role="separator" className="my-1 h-px bg-gray-100" />
              );
            }
            const Icon = entry.icon;
            const danger = entry.tone === 'danger';
            return (
              <button
                key={entry.label}
                type="button"
                role="menuitem"
                tabIndex={-1}
                aria-disabled={entry.disabled || undefined}
                // Keeps focus where it is: Safari would otherwise blur the menu away first.
                onMouseDown={(event) => event.preventDefault()}
                onClick={() => {
                  if (entry.disabled) return;
                  // Back on the button first, so a dialog the item opens can take focus.
                  close();
                  entry.onSelect();
                }}
                className={`flex min-h-11 w-full items-center gap-2 px-3 text-left text-sm focus:outline-none sm:min-h-9 ${
                  danger
                    ? 'text-danger-700 hover:bg-danger-50 focus-visible:bg-danger-50'
                    : 'text-gray-700 hover:bg-gray-100 focus-visible:bg-gray-100'
                } ${entry.disabled ? 'cursor-not-allowed opacity-50' : ''}`}
              >
                {Icon && (
                  <Icon
                    className={`h-4 w-4 shrink-0 ${danger ? 'text-danger-600' : 'text-gray-400'}`}
                    aria-hidden="true"
                  />
                )}
                {entry.label}
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}
