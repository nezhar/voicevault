import { forwardRef } from 'react';
import type { ButtonHTMLAttributes, ReactNode } from 'react';
import { Loader2 } from 'lucide-react';
import type { LucideIcon } from 'lucide-react';

export type ButtonVariant = 'primary' | 'secondary' | 'danger' | 'ghost';
export type ButtonSize = 'sm' | 'md';

const base =
  'inline-flex shrink-0 items-center justify-center gap-2 rounded-control font-medium transition-colors ' +
  'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-500 focus-visible:ring-offset-2 ' +
  'disabled:cursor-not-allowed disabled:opacity-50';

const variants: Record<ButtonVariant, string> = {
  primary: 'bg-primary-600 text-white hover:bg-primary-700',
  secondary: 'border border-gray-300 bg-white text-gray-700 hover:bg-gray-50',
  danger: 'bg-danger-600 text-white hover:bg-danger-700 focus-visible:ring-danger-500',
  ghost: 'text-gray-600 hover:bg-gray-100 hover:text-gray-900',
};

// 44px touch targets on phones, the denser desktop size from sm up.
const sizes: Record<ButtonSize, string> = {
  sm: 'min-h-10 px-3 text-xs sm:min-h-8',
  md: 'min-h-11 px-4 text-sm sm:min-h-9',
};

const buttonClasses = (variant: ButtonVariant = 'secondary', size: ButtonSize = 'md') =>
  `${base} ${variants[variant]} ${sizes[size]}`;

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: ButtonSize;
  icon?: LucideIcon;
  /** Shows a spinner in place of the icon and disables the button. */
  loading?: boolean;
  children?: ReactNode;
}

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  {
    variant = 'secondary',
    size = 'md',
    icon: Icon,
    loading = false,
    disabled,
    className = '',
    type = 'button',
    children,
    ...props
  },
  ref,
) {
  const iconClass = size === 'sm' ? 'h-3.5 w-3.5' : 'h-4 w-4';
  return (
    <button
      ref={ref}
      type={type}
      disabled={disabled || loading}
      aria-busy={loading || undefined}
      className={`${buttonClasses(variant, size)} ${className}`}
      {...props}
    >
      {loading ? (
        <Loader2 className={`${iconClass} animate-spin`} aria-hidden="true" />
      ) : (
        Icon && <Icon className={iconClass} aria-hidden="true" />
      )}
      {children}
    </button>
  );
});

export type IconButtonVariant = 'ghost' | 'primary' | 'danger';

const iconVariants: Record<IconButtonVariant, string> = {
  ghost: 'text-gray-400 hover:bg-gray-100 hover:text-gray-700',
  primary: 'text-gray-400 hover:bg-primary-50 hover:text-primary-600',
  danger: 'text-gray-400 hover:bg-danger-50 hover:text-danger-600',
};

export interface IconButtonProps extends Omit<
  ButtonHTMLAttributes<HTMLButtonElement>,
  'children' | 'aria-label'
> {
  icon: LucideIcon;
  /** Required: it is the accessible name and the tooltip, since the button has no text. */
  label: string;
  variant?: IconButtonVariant;
}

export const IconButton = forwardRef<HTMLButtonElement, IconButtonProps>(function IconButton(
  { icon: Icon, label, variant = 'ghost', className = '', type = 'button', title, ...props },
  ref,
) {
  return (
    <button
      ref={ref}
      type={type}
      aria-label={label}
      title={title ?? label}
      className={
        'inline-flex min-h-11 min-w-11 shrink-0 items-center justify-center rounded-control transition-colors ' +
        'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-500 ' +
        `disabled:cursor-not-allowed disabled:opacity-50 sm:min-h-9 sm:min-w-9 ${iconVariants[variant]} ${className}`
      }
      {...props}
    >
      <Icon className="h-5 w-5 sm:h-4 sm:w-4" aria-hidden="true" />
    </button>
  );
});
