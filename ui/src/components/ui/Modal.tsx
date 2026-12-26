import { Fragment, useMemo, useRef } from 'react';
import type { FormEvent, MutableRefObject, ReactNode } from 'react';
import { Dialog, Transition } from '@headlessui/react';
import { X } from 'lucide-react';
import type { LucideIcon } from 'lucide-react';

import { IconButton } from './Button';

export type ModalSize = 'sm' | 'md' | 'lg' | 'xl' | '2xl' | '3xl' | '4xl' | '6xl';

const widths: Record<ModalSize, string> = {
  sm: 'sm:max-w-sm',
  md: 'sm:max-w-md',
  lg: 'sm:max-w-lg',
  xl: 'sm:max-w-xl',
  '2xl': 'sm:max-w-2xl',
  '3xl': 'sm:max-w-3xl',
  '4xl': 'sm:max-w-4xl',
  '6xl': 'sm:max-w-6xl',
};

export interface ModalProps {
  open: boolean;
  onClose: () => void;
  title: ReactNode;
  description?: ReactNode;
  icon?: LucideIcon;
  tone?: 'default' | 'danger';
  size?: ModalSize;
  /** Full screen on phones and 85% of the height from sm up, for dialogs that scroll inside. */
  tall?: boolean;
  /** While true, Escape, clicks outside and the close button do nothing, e.g. during a save. */
  locked?: boolean;
  /** Clicks outside close the dialog. Off for dialogs holding long unsaved input. */
  closeOnBackdrop?: boolean;
  closeButton?: boolean;
  closeLabel?: string;
  /** Extra controls in the header, before the close button. */
  headerActions?: ReactNode;
  /** A row under the description, e.g. small tools; not part of the accessible description. */
  headerExtra?: ReactNode;
  footer?: ReactNode;
  /** Wraps body and footer in a form, so a submit button can sit in the footer. */
  onSubmit?: (event: FormEvent<HTMLFormElement>) => void;
  /**
   * Focused on open. Without it, the element marked `data-autofocus` (React's autoFocus
   * loses to headlessui's own initial focus), else the first focusable one.
   */
  initialFocus?: MutableRefObject<HTMLElement | null>;
  /** Replaces the body's padding and scrolling, for dialogs that lay out their own regions. */
  bodyClassName?: string;
  /** Lines under the header and over the footer; off for short alerts. */
  dividers?: boolean;
  children?: ReactNode;
}

/**
 * The one dialog shell: a bottom sheet on phones, a centred panel from sm up. headlessui
 * traps focus, locks page scroll, hides the page from assistive tech, restores focus on
 * close and handles nested dialogs (a confirmation opened from inside another dialog).
 */
export function Modal({
  open,
  onClose,
  title,
  description,
  icon: Icon,
  tone = 'default',
  size = 'lg',
  tall = false,
  locked = false,
  closeOnBackdrop = true,
  closeButton = true,
  closeLabel = 'Close',
  headerActions,
  headerExtra,
  footer,
  onSubmit,
  initialFocus,
  bodyClassName = 'min-h-0 flex-1 overflow-y-auto px-4 py-4 sm:px-6',
  dividers = true,
  children,
}: ModalProps) {
  const panelRef = useRef<HTMLDivElement>(null);
  // headlessui reads the ref once the panel is in the document.
  const markedFocus = useMemo(
    () => ({
      get current() {
        return panelRef.current?.querySelector<HTMLElement>('[data-autofocus]') ?? null;
      },
    }),
    [],
  );
  // headlessui reports Escape and outside clicks through the same onClose; remember
  // whether the last press started outside the panel to tell the two apart.
  const pressedOutside = useRef(false);

  const handleClose = () => {
    const fromOutside = pressedOutside.current;
    pressedOutside.current = false;
    if (locked || (fromOutside && !closeOnBackdrop)) return;
    onClose();
  };

  const trackPress = (event: { target: EventTarget }) => {
    pressedOutside.current = !panelRef.current?.contains(event.target as Node);
  };

  const panelShape = tall
    ? 'h-[100dvh] sm:h-[85vh] sm:rounded-dialog'
    : 'max-h-[92dvh] rounded-t-dialog sm:max-h-[85vh] sm:rounded-dialog';

  const content = (
    <>
      <div className={bodyClassName}>{children}</div>
      {footer && (
        <div
          className={`flex flex-wrap items-center justify-end gap-2 bg-gray-50 px-4 pb-[max(0.75rem,env(safe-area-inset-bottom))] pt-3 sm:px-6 ${
            dividers ? 'border-t border-gray-200' : ''
          }`}
        >
          {footer}
        </div>
      )}
    </>
  );

  return (
    <Transition appear show={open} as={Fragment}>
      <Dialog
        as="div"
        className="relative z-50"
        onClose={handleClose}
        initialFocus={initialFocus ?? markedFocus}
        onKeyDownCapture={() => {
          pressedOutside.current = false;
        }}
      >
        <Transition.Child
          as={Fragment}
          enter="ease-out duration-200"
          enterFrom="opacity-0"
          enterTo="opacity-100"
          leave="ease-in duration-150"
          leaveFrom="opacity-100"
          leaveTo="opacity-0"
        >
          <div className="fixed inset-0 bg-gray-900/50" aria-hidden="true" />
        </Transition.Child>

        <div
          className="fixed inset-0 overflow-y-auto"
          onPointerDownCapture={trackPress}
          onMouseDownCapture={trackPress}
          onTouchStartCapture={trackPress}
        >
          <div className="flex min-h-full items-end justify-center sm:items-center sm:p-4">
            <Transition.Child
              as={Fragment}
              enter="ease-out duration-200"
              enterFrom="opacity-0 translate-y-4 sm:translate-y-0 sm:scale-95"
              enterTo="opacity-100 translate-y-0 sm:scale-100"
              leave="ease-in duration-150"
              leaveFrom="opacity-100 translate-y-0 sm:scale-100"
              leaveTo="opacity-0 translate-y-4 sm:translate-y-0 sm:scale-95"
            >
              <Dialog.Panel
                ref={panelRef}
                className={`flex w-full flex-col overflow-hidden bg-white text-left shadow-2xl ${panelShape} ${widths[size]}`}
              >
                <div
                  className={`flex items-start gap-3 px-4 py-3 sm:px-6 sm:py-4 ${
                    dividers ? 'border-b border-gray-200' : ''
                  }`}
                >
                  {Icon && (
                    <div
                      className={`shrink-0 rounded-full p-2 ${
                        tone === 'danger'
                          ? 'bg-danger-50 text-danger-600'
                          : 'bg-primary-50 text-primary-600'
                      }`}
                    >
                      <Icon className="h-5 w-5" aria-hidden="true" />
                    </div>
                  )}
                  <div className="min-w-0 flex-1 self-center">
                    <Dialog.Title
                      as="h2"
                      className="break-words text-lg font-semibold text-gray-900"
                    >
                      {title}
                    </Dialog.Title>
                    {description && (
                      <Dialog.Description as="div" className="mt-0.5 text-sm text-gray-500">
                        {description}
                      </Dialog.Description>
                    )}
                    {headerExtra}
                  </div>
                  {headerActions}
                  {closeButton && (
                    <IconButton
                      icon={X}
                      label={closeLabel}
                      onClick={onClose}
                      disabled={locked}
                      className="-mr-2 sm:-mr-3"
                    />
                  )}
                </div>

                {onSubmit ? (
                  <form className="flex min-h-0 flex-1 flex-col" onSubmit={onSubmit}>
                    {content}
                  </form>
                ) : (
                  content
                )}
              </Dialog.Panel>
            </Transition.Child>
          </div>
        </div>
      </Dialog>
    </Transition>
  );
}
