import { useRef } from 'react';
import type { ReactNode } from 'react';
import { Dialog } from '@headlessui/react';
import { AlertTriangle, HelpCircle } from 'lucide-react';

import { Button } from './Button';
import { Modal } from './Modal';

interface Props {
  open: boolean;
  title: string;
  description: ReactNode;
  confirmLabel: string;
  busy?: boolean;
  destructive?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}

/** Replacement for window.confirm: styleable, keyboard-friendly, works in iframes. */
export function ConfirmDialog({
  open,
  title,
  description,
  confirmLabel,
  busy = false,
  destructive = true,
  onConfirm,
  onCancel,
}: Props) {
  // Cancel takes the focus, so Enter never confirms by accident.
  const cancelRef = useRef<HTMLButtonElement>(null);

  return (
    <Modal
      open={open}
      onClose={onCancel}
      title={title}
      icon={destructive ? AlertTriangle : HelpCircle}
      tone={destructive ? 'danger' : 'default'}
      size="md"
      locked={busy}
      closeButton={false}
      initialFocus={cancelRef}
      dividers={false}
      bodyClassName="px-4 pb-4 sm:px-6"
      footer={
        <>
          <Button ref={cancelRef} onClick={onCancel} disabled={busy}>
            Cancel
          </Button>
          <Button variant={destructive ? 'danger' : 'primary'} onClick={onConfirm} loading={busy}>
            {busy ? 'Working…' : confirmLabel}
          </Button>
        </>
      }
    >
      {/* Inside the dialog's context, so it becomes the dialog's accessible description. */}
      <Dialog.Description as="div" className="text-sm text-gray-600 pl-12">
        {description}
      </Dialog.Description>
    </Modal>
  );
}
