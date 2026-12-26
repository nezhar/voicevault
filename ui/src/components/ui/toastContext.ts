import { createContext } from 'react';
import type { ReactNode } from 'react';

export type ToastTone = 'neutral' | 'success' | 'error';

/** Why a toast went away: its time ran out, its action was used, or it was closed. */
export type ToastCloseReason = 'timeout' | 'action' | 'dismiss';

export interface ToastOptions {
  message: ReactNode;
  tone?: ToastTone;
  /** One button, e.g. Undo. Using it closes the toast with reason 'action'. */
  action?: { label: string; onAction: () => void };
  /** Milliseconds; the countdown pauses while the pointer or focus is on the toast. */
  duration?: number;
  onClose?: (reason: ToastCloseReason) => void;
}

export interface ToastApi {
  show: (options: ToastOptions) => string;
  dismiss: (id: string) => void;
}

export const ToastContext = createContext<ToastApi | null>(null);
