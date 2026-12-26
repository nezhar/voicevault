import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { AlertCircle, CheckCircle2, X } from 'lucide-react';

import { ToastContext } from './toastContext';
import type { ToastApi, ToastCloseReason, ToastOptions } from './toastContext';

const DEFAULT_DURATION = 5000;
// Older toasts make room; each still reports how it closed.
const MAX_VISIBLE = 3;

interface ToastRecord extends ToastOptions {
  id: string;
}

let nextId = 0;

function ToastItem({
  toast,
  onClose,
}: {
  toast: ToastRecord;
  onClose: (id: string, reason: ToastCloseReason) => void;
}) {
  const [paused, setPaused] = useState(false);
  const remaining = useRef(toast.duration ?? DEFAULT_DURATION);

  useEffect(() => {
    if (paused) return;
    const startedAt = Date.now();
    const timer = window.setTimeout(() => onClose(toast.id, 'timeout'), remaining.current);
    return () => {
      window.clearTimeout(timer);
      remaining.current = Math.max(remaining.current - (Date.now() - startedAt), 0);
    };
  }, [paused, toast.id, onClose]);

  const tone = toast.tone ?? 'neutral';
  const Icon = tone === 'error' ? AlertCircle : tone === 'success' ? CheckCircle2 : null;

  return (
    <div
      role={tone === 'error' ? 'alert' : undefined}
      className="pointer-events-auto flex w-full max-w-md items-center gap-3 rounded-card bg-gray-900 py-2 pl-4 pr-2 text-sm text-white shadow-lg"
      onMouseEnter={() => setPaused(true)}
      onMouseLeave={() => setPaused(false)}
      onFocus={() => setPaused(true)}
      onBlur={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setPaused(false);
      }}
    >
      {Icon && (
        <Icon
          className={`h-4 w-4 shrink-0 ${tone === 'error' ? 'text-danger-300' : 'text-success-300'}`}
          aria-hidden="true"
        />
      )}
      <div className="min-w-0 flex-1 break-words py-1">{toast.message}</div>
      {toast.action && (
        <button
          type="button"
          onClick={() => {
            toast.action?.onAction();
            onClose(toast.id, 'action');
          }}
          className="min-h-10 shrink-0 rounded-control px-3 font-semibold text-primary-300 hover:bg-white/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-300 sm:min-h-8"
        >
          {toast.action.label}
        </button>
      )}
      <button
        type="button"
        onClick={() => onClose(toast.id, 'dismiss')}
        aria-label="Dismiss"
        title="Dismiss"
        className="flex min-h-10 min-w-10 shrink-0 items-center justify-center rounded-control text-gray-400 hover:bg-white/10 hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-300 sm:min-h-8 sm:min-w-8"
      >
        <X className="h-4 w-4" aria-hidden="true" />
      </button>
    </div>
  );
}

/**
 * Short notices at the bottom of the screen, with an optional action such as Undo.
 * They render into their own layer on <body>: headlessui makes the app root inert while
 * a dialog is open, and a toast must stay readable and clickable then.
 */
export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<ToastRecord[]>([]);
  const toastsRef = useRef<ToastRecord[]>([]);

  const update = useCallback((next: ToastRecord[]) => {
    toastsRef.current = next;
    setToasts(next);
  }, []);

  const close = useCallback(
    (id: string, reason: ToastCloseReason) => {
      const toast = toastsRef.current.find((current) => current.id === id);
      if (!toast) return;
      update(toastsRef.current.filter((current) => current.id !== id));
      toast.onClose?.(reason);
    },
    [update],
  );

  const show = useCallback(
    (options: ToastOptions) => {
      const id = `toast-${++nextId}`;
      const all = [...toastsRef.current, { ...options, id }];
      const overflow = all.slice(0, Math.max(all.length - MAX_VISIBLE, 0));
      update(all.slice(overflow.length));
      overflow.forEach((toast) => toast.onClose?.('dismiss'));
      return id;
    },
    [update],
  );

  const dismiss = useCallback((id: string) => close(id, 'dismiss'), [close]);

  const api = useMemo<ToastApi>(() => ({ show, dismiss }), [show, dismiss]);

  return (
    <ToastContext.Provider value={api}>
      {children}
      {createPortal(
        <div
          aria-live="polite"
          className="pointer-events-none fixed inset-x-0 bottom-0 z-toast flex flex-col items-center gap-2 px-3 pb-[max(1rem,env(safe-area-inset-bottom))]"
        >
          {toasts.map((toast) => (
            <ToastItem key={toast.id} toast={toast} onClose={close} />
          ))}
        </div>,
        document.body,
      )}
    </ToastContext.Provider>
  );
}
