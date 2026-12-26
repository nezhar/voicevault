import type { ReactNode } from 'react';
import type { LucideIcon } from 'lucide-react';

export type BadgeTone = 'neutral' | 'primary' | 'success' | 'warning' | 'danger';

const tones: Record<BadgeTone, string> = {
  neutral: 'border-gray-200 bg-gray-50 text-gray-600',
  primary: 'border-primary-200 bg-primary-50 text-primary-700',
  success: 'border-success-200 bg-success-50 text-success-700',
  warning: 'border-warning-200 bg-warning-50 text-warning-700',
  danger: 'border-danger-200 bg-danger-50 text-danger-700',
};

export interface BadgeProps {
  tone?: BadgeTone;
  icon?: LucideIcon;
  /** Tooltip, e.g. what the badge means or its full text when cut. */
  title?: string;
  className?: string;
  children: ReactNode;
}

/** A small pill for a state or a label: status, project, "Edited". */
export function Badge({
  tone = 'neutral',
  icon: Icon,
  title,
  className = '',
  children,
}: BadgeProps) {
  return (
    <span
      title={title}
      className={`inline-flex max-w-full items-center gap-1 rounded-full border px-2.5 py-0.5 text-xs font-medium ${tones[tone]} ${className}`}
    >
      {Icon && <Icon className="h-3 w-3 shrink-0" aria-hidden="true" />}
      <span className="truncate">{children}</span>
    </span>
  );
}
