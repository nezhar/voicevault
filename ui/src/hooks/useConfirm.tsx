import { useCallback, useEffect, useRef, useState } from 'react';
import type { ReactNode } from 'react';

import { ConfirmDialog } from '../components/ui/ConfirmDialog';

export interface ConfirmOptions {
  title: string;
  description: ReactNode;
  confirmLabel: string;
  /** Red confirm button and warning icon; default true. */
  destructive?: boolean;
}

/**
 * `await confirm({...})` in place of window.confirm. Render `confirmDialog` inside the
 * component, so that a confirmation asked from inside a dialog nests in it.
 */
export function useConfirm() {
  const [options, setOptions] = useState<ConfirmOptions | null>(null);
  const [open, setOpen] = useState(false);
  const resolveRef = useRef<((confirmed: boolean) => void) | null>(null);

  const settle = useCallback((confirmed: boolean) => {
    resolveRef.current?.(confirmed);
    resolveRef.current = null;
    setOpen(false);
  }, []);

  const confirm = useCallback((next: ConfirmOptions) => {
    // A second question replaces the first, which counts as cancelled.
    resolveRef.current?.(false);
    setOptions(next);
    setOpen(true);
    return new Promise<boolean>((resolve) => {
      resolveRef.current = resolve;
    });
  }, []);

  // Unmounting with a question open must not leave its caller waiting forever.
  useEffect(() => () => resolveRef.current?.(false), []);

  const confirmDialog = options ? (
    <ConfirmDialog
      open={open}
      title={options.title}
      description={options.description}
      confirmLabel={options.confirmLabel}
      destructive={options.destructive ?? true}
      onConfirm={() => settle(true)}
      onCancel={() => settle(false)}
    />
  ) : null;

  return { confirm, confirmDialog };
}
