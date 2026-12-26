/** A grey placeholder block, pulsing while the content it stands for loads. */
export function Skeleton({ className = '' }: { className?: string }) {
  return (
    <div className={`animate-pulse rounded-control bg-gray-200 ${className}`} aria-hidden="true" />
  );
}
