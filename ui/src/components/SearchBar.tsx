import { forwardRef, useEffect, useRef, useState } from 'react';
import type { KeyboardEvent } from 'react';
import { Search, X } from 'lucide-react';

interface SearchBarProps {
  value: string;
  /**
   * Called once typing pauses. May resolve false when the search was not applied (the
   * user stayed on a page that holds unsaved edits): the box then shows `value` again.
   */
  onChange: (value: string) => void | boolean | Promise<boolean>;
  placeholder?: string;
  debounceMs?: number;
  /** A key shown at the right while the box is empty, e.g. "/". */
  shortcutHint?: string;
  onEscape?: () => void;
}

export const SearchBar = forwardRef<HTMLInputElement, SearchBarProps>(function SearchBar(
  {
    value,
    onChange,
    placeholder = 'Search by title, transcript, or summary...',
    debounceMs = 300,
    shortcutHint,
    onEscape,
  },
  ref,
) {
  const [localValue, setLocalValue] = useState(value);
  const timer = useRef<number | undefined>(undefined);
  const onChangeRef = useRef(onChange);
  onChangeRef.current = onChange;
  const valueRef = useRef(value);
  valueRef.current = value;

  // Sync with external value changes, e.g. a reset on logout.
  useEffect(() => {
    setLocalValue(value);
  }, [value]);

  useEffect(() => () => window.clearTimeout(timer.current), []);

  // Only typing reports a search, so a parent's re-render never repeats one.
  const emit = (next: string) => {
    void Promise.resolve(onChangeRef.current(next)).then((applied) => {
      if (applied === false) setLocalValue(valueRef.current);
    });
  };

  const handleInput = (next: string) => {
    setLocalValue(next);
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => emit(next), debounceMs);
  };

  const handleClear = () => {
    window.clearTimeout(timer.current);
    setLocalValue('');
    emit('');
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === 'Escape') {
      if (localValue) {
        handleClear();
      } else {
        onEscape?.();
      }
    }
  };

  return (
    <div className="relative w-full">
      <Search
        className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-gray-400"
        aria-hidden="true"
      />
      <input
        ref={ref}
        type="search"
        value={localValue}
        onChange={(e) => handleInput(e.target.value)}
        onKeyDown={handleKeyDown}
        placeholder={placeholder}
        aria-label="Search entries"
        className="min-h-11 w-full rounded-control border border-gray-300 bg-white py-2 pl-9 pr-10 text-sm placeholder:text-gray-400 focus:border-transparent focus:outline-none focus:ring-2 focus:ring-primary-500 sm:min-h-9 [&::-webkit-search-cancel-button]:hidden"
      />
      {localValue ? (
        <button
          type="button"
          onClick={handleClear}
          className="absolute right-1 top-1/2 flex h-9 w-9 -translate-y-1/2 items-center justify-center rounded-control text-gray-400 transition-colors hover:text-gray-600 sm:h-7 sm:w-7"
          aria-label="Clear search"
        >
          <X className="h-4 w-4" />
        </button>
      ) : (
        shortcutHint && (
          <kbd
            className="pointer-events-none absolute right-2.5 top-1/2 hidden -translate-y-1/2 rounded border border-gray-200 bg-gray-50 px-1.5 font-sans text-xs text-gray-400 sm:block"
            aria-hidden="true"
          >
            {shortcutHint}
          </kbd>
        )
      )}
    </div>
  );
});
