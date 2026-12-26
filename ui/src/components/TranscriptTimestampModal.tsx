import React, {
  Fragment,
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from 'react';
import axios from 'axios';
import { Dialog, Transition } from '@headlessui/react';
import { AlertCircle, Check, Loader2, Lock, PenLine, Undo2, Unlock, X } from 'lucide-react';
import { entryApi } from '../services/api';
import {
  Entry,
  TranscriptLine as EditableLine,
  TranscriptSegment,
  TranscriptWord,
  isTranscriptEditable,
} from '../types';
import { errorFrom } from '../utils/errors';
import { SubtitleDownloadButton } from './SubtitleDownloadButton';

interface TranscriptTimestampModalProps {
  entry: Entry;
  isOpen: boolean;
  onClose: () => void;
  // The caller may edit the transcript (editor role and entries.edit).
  canEdit?: boolean;
  // Open straight in edit mode.
  startEditing?: boolean;
  // A line was saved: the entry's transcript changed.
  onTranscriptChanged?: (entryId: string) => void;
}

type TranscriptLineKind = 'word' | 'segment';

interface TranscriptLine {
  start: number;
  end: number;
  kind: TranscriptLineKind;
  // Populated for kind === 'word'
  words?: TranscriptWord[];
  // Populated for kind === 'segment'
  text?: string;
}

// Whisper word streams have no segment breaks, so we group on long pauses,
// sentence-ending punctuation, and a time/word ceiling — whichever hits first.
const LINE_PAUSE_SECONDS = 0.6;
const LINE_MAX_DURATION_SECONDS = 10;
const LINE_MAX_WORDS = 18;
const SENTENCE_END = /[.!?…]["')\]]?$/;

// Window during which scroll events triggered by our own scrollIntoView call
// should be ignored — anything later is a real user interaction.
const PROGRAMMATIC_SCROLL_GRACE_MS = 250;

const formatTimestamp = (seconds: number): string => {
  if (!Number.isFinite(seconds) || seconds < 0) return '00:00';
  const totalSeconds = Math.floor(seconds);
  const hours = Math.floor(totalSeconds / 3600);
  const minutes = Math.floor((totalSeconds % 3600) / 60);
  const secs = totalSeconds % 60;
  const mm = String(minutes).padStart(2, '0');
  const ss = String(secs).padStart(2, '0');
  return hours > 0 ? `${String(hours).padStart(2, '0')}:${mm}:${ss}` : `${mm}:${ss}`;
};

const groupWordsIntoLines = (words: TranscriptWord[]): TranscriptLine[] => {
  if (!words.length) return [];

  const lines: TranscriptLine[] = [];
  let current: TranscriptWord[] = [];
  let lineStart = words[0].start;

  const flush = () => {
    if (current.length) {
      lines.push({
        start: lineStart,
        end: current[current.length - 1].end,
        kind: 'word',
        words: current,
      });
      current = [];
    }
  };

  for (let i = 0; i < words.length; i++) {
    const word = words[i];
    const previous = current[current.length - 1];

    if (!previous) {
      lineStart = word.start;
      current.push(word);
      continue;
    }

    const gap = word.start - previous.end;
    const lineDuration = previous.end - lineStart;
    const sentenceBreak = SENTENCE_END.test(previous.word.trim());

    if (
      gap >= LINE_PAUSE_SECONDS ||
      sentenceBreak ||
      lineDuration >= LINE_MAX_DURATION_SECONDS ||
      current.length >= LINE_MAX_WORDS
    ) {
      flush();
      lineStart = word.start;
    }

    current.push(word);
  }

  flush();
  return lines;
};

const segmentsToLines = (segments: TranscriptSegment[]): TranscriptLine[] =>
  segments
    .filter((s) => s.text && s.text.trim().length > 0)
    .map((segment) => ({
      start: segment.start,
      end: segment.end,
      kind: 'segment' as const,
      text: segment.text,
    }));

// Locate the line containing a given audio time. Words have small gaps, so a
// linear scan with "last line whose start ≤ time" is robust and cheap.
const findActiveLineIndex = (lines: { start: number }[], time: number): number => {
  if (!lines.length || time < lines[0].start) return -1;
  let lo = 0;
  let hi = lines.length - 1;
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1;
    if (lines[mid].start <= time) lo = mid;
    else hi = mid - 1;
  }
  return lo;
};

const conflictMessage = (current: string) =>
  `Someone else changed this line to “${current}”. Save again to replace it with your text, or press Esc to keep theirs.`;

// A textarea as tall as its text, so a line reads like the transcript around it.
const LineField: React.FC<React.TextareaHTMLAttributes<HTMLTextAreaElement> & { value: string }> = (
  props,
) => {
  const ref = useRef<HTMLTextAreaElement | null>(null);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = `${el.scrollHeight}px`;
  }, [props.value]);
  return <textarea ref={ref} rows={1} {...props} />;
};

export const TranscriptTimestampModal: React.FC<TranscriptTimestampModalProps> = ({
  entry,
  isOpen,
  onClose,
  canEdit = false,
  startEditing = false,
  onTranscriptChanged,
}) => {
  const lines = useMemo<TranscriptLine[]>(() => {
    if (entry.transcript_words && entry.transcript_words.length > 0) {
      return groupWordsIntoLines(entry.transcript_words);
    }
    if (entry.transcript_segments && entry.transcript_segments.length > 0) {
      return segmentsToLines(entry.transcript_segments);
    }
    return [];
  }, [entry.transcript_words, entry.transcript_segments]);

  const hasLines = lines.length > 0;
  const hasPlainTranscript = !hasLines && !!entry.transcript && entry.transcript.trim().length > 0;
  const hasNothing = !hasLines && !hasPlainTranscript;

  const audioRef = useRef<HTMLAudioElement | null>(null);
  const lineRefs = useRef<Array<HTMLDivElement | null>>([]);
  const programmaticScrollUntilRef = useRef(0);

  const [audioUrl, setAudioUrl] = useState<string | null>(null);
  const [audioError, setAudioError] = useState<string | null>(null);
  const [isLoadingAudio, setIsLoadingAudio] = useState(false);
  const [currentTime, setCurrentTime] = useState(0);
  const [autoScroll, setAutoScroll] = useState(true);

  // Edit mode works on the server's lines: each one is saved on its own and
  // stored as an annotation.
  const editable = canEdit && isTranscriptEditable(entry);
  const [editing, setEditing] = useState(false);
  const [editLines, setEditLines] = useState<EditableLine[] | null>(null);
  const [editTimed, setEditTimed] = useState(false);
  const [linesLoading, setLinesLoading] = useState(false);
  const [linesError, setLinesError] = useState<string | null>(null);
  const [drafts, setDrafts] = useState<Record<number, string>>({});
  const [saving, setSaving] = useState<Record<number, boolean>>({});
  const [lineErrors, setLineErrors] = useState<Record<number, string>>({});
  const [focusedLine, setFocusedLine] = useState<number | null>(null);
  const editLineRefs = useRef<Array<HTMLDivElement | null>>([]);
  // Escape undoes a draft; the blur that follows must not save it.
  const discardOnBlurRef = useRef(false);
  // Saves still running, and lines whose last save failed (their draft is
  // kept): leaving edit mode or the dialog waits for the one and asks about
  // the other, so no correction is dropped unseen.
  const pendingSavesRef = useRef(new Set<Promise<boolean>>());
  const failedLinesRef = useRef(new Set<number>());
  const [leaving, setLeaving] = useState(false);

  const isEditing = editing && editable;
  const timedEditLines = useMemo(
    () => (editTimed && editLines ? editLines.map((line) => ({ start: line.start ?? 0 })) : []),
    [editLines, editTimed],
  );

  const activeLineIndex = useMemo(
    () => findActiveLineIndex(isEditing ? timedEditLines : lines, currentTime),
    [isEditing, timedEditLines, lines, currentTime],
  );

  // Load the audio blob when the modal opens. Skip the request entirely if the
  // entry has no audio attached yet.
  useEffect(() => {
    if (!isOpen) return;

    setAudioUrl(null);
    setAudioError(null);
    setCurrentTime(0);
    setAutoScroll(true);
    setEditing(startEditing);
    setEditLines(null);
    setDrafts({});
    setLineErrors({});

    if (!entry.has_audio) {
      setIsLoadingAudio(false);
      return;
    }

    let cancelled = false;
    let createdUrl: string | null = null;
    setIsLoadingAudio(true);

    (async () => {
      try {
        const { url } = await entryApi.getAudioBlobUrl(entry.id);
        if (cancelled) {
          URL.revokeObjectURL(url);
          return;
        }
        createdUrl = url;
        setAudioUrl(url);
      } catch (err) {
        if (cancelled) return;
        const message = err instanceof Error ? err.message : 'Failed to load audio.';
        setAudioError(message);
      } finally {
        if (!cancelled) setIsLoadingAudio(false);
      }
    })();

    return () => {
      cancelled = true;
      if (createdUrl) URL.revokeObjectURL(createdUrl);
    };
    // startEditing only matters when the dialog opens.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isOpen, entry.id, entry.has_audio]);

  const loadEditLines = useCallback(async (): Promise<EditableLine[] | null> => {
    setLinesLoading(true);
    setLinesError(null);
    try {
      const result = await entryApi.getTranscriptLines(entry.id);
      setEditLines(result.lines);
      setEditTimed(result.timed);
      return result.lines;
    } catch (err) {
      setLinesError(errorFrom(err, 'Could not load the transcript for editing.'));
      return null;
    } finally {
      setLinesLoading(false);
    }
  }, [entry.id]);

  useEffect(() => {
    if (isOpen && isEditing && editLines === null) void loadEditLines();
  }, [isOpen, isEditing, editLines, loadEditLines]);

  // Reset line refs when the line set changes so we don't keep stale entries.
  useEffect(() => {
    lineRefs.current = new Array(lines.length).fill(null);
  }, [lines.length]);

  // Auto-scroll the active line into view when it changes — but only when the
  // user hasn't taken over scrolling (autoScroll === true), and never away
  // from a line being typed in.
  useEffect(() => {
    if (!autoScroll) return;
    if (activeLineIndex < 0) return;
    if (isEditing && focusedLine !== null) return;
    const el = (isEditing ? editLineRefs : lineRefs).current[activeLineIndex];
    if (!el) return;
    programmaticScrollUntilRef.current = Date.now() + PROGRAMMATIC_SCROLL_GRACE_MS;
    el.scrollIntoView({ behavior: 'smooth', block: 'center' });
  }, [activeLineIndex, autoScroll, isEditing, focusedLine]);

  const handleTranscriptScroll = useCallback(() => {
    if (!autoScroll) return;
    if (Date.now() < programmaticScrollUntilRef.current) return;
    setAutoScroll(false);
  }, [autoScroll]);

  const handleTimeUpdate = useCallback(() => {
    const audio = audioRef.current;
    if (!audio) return;
    setCurrentTime(audio.currentTime);
  }, []);

  const handleSeekTo = useCallback((time: number) => {
    const audio = audioRef.current;
    if (!audio) return;
    audio.currentTime = time;
    setCurrentTime(time);
    // A user-initiated seek is an intentional jump; re-enable auto-follow so
    // the transcript snaps to the new position.
    setAutoScroll(true);
    if (audio.paused) {
      void audio.play().catch(() => {
        /* autoplay may be blocked — that's fine, user will hit play */
      });
    }
  }, []);

  const handleToggleAutoScroll = useCallback(() => {
    setAutoScroll((prev) => {
      const next = !prev;
      if (next && activeLineIndex >= 0) {
        // Re-enabling: snap immediately to the active line.
        const el = (isEditing ? editLineRefs : lineRefs).current[activeLineIndex];
        if (el) {
          programmaticScrollUntilRef.current = Date.now() + PROGRAMMATIC_SCROLL_GRACE_MS;
          el.scrollIntoView({ behavior: 'smooth', block: 'center' });
        }
      }
      return next;
    });
  }, [activeLineIndex, isEditing]);

  const clearDraft = (index: number) =>
    setDrafts((prev) => {
      const next = { ...prev };
      delete next[index];
      return next;
    });

  const setLineError = (index: number, message: string | null) =>
    setLineErrors((prev) => {
      const next = { ...prev };
      if (message) next[index] = message;
      else delete next[index];
      return next;
    });

  // True when the line holds the text: saved, or unchanged.
  const persistLine = async (line: EditableLine, text: string): Promise<boolean> => {
    if (text === line.text) {
      clearDraft(line.index);
      setLineError(line.index, null);
      return true;
    }
    setSaving((prev) => ({ ...prev, [line.index]: true }));
    setLineError(line.index, null);
    try {
      const updated = await entryApi.editTranscriptLine(entry.id, line.index, text, line.text);
      setEditLines((prev) =>
        prev ? prev.map((current) => (current.index === updated.index ? updated : current)) : prev,
      );
      clearDraft(line.index);
      onTranscriptChanged?.(entry.id);
      return true;
    } catch (err) {
      if (axios.isAxiosError(err) && err.response?.status === 409) {
        // Someone saved this line first: show their text, keep ours to retry.
        const fresh = await loadEditLines();
        const current = fresh?.find((candidate) => candidate.index === line.index);
        setLineError(
          line.index,
          current && current.text !== line.text
            ? conflictMessage(current.text)
            : errorFrom(err, 'This line could not be saved.'),
        );
      } else {
        setLineError(line.index, errorFrom(err, 'This line could not be saved.'));
      }
      return false;
    } finally {
      setSaving((prev) => {
        const next = { ...prev };
        delete next[line.index];
        return next;
      });
    }
  };

  const saveLine = (line: EditableLine, text: string): Promise<boolean> => {
    const save = persistLine(line, text).then((saved) => {
      if (saved) failedLinesRef.current.delete(line.index);
      else failedLinesRef.current.add(line.index);
      return saved;
    });
    pendingSavesRef.current.add(save);
    void save.finally(() => pendingSavesRef.current.delete(save));
    return save;
  };

  const handleLineKeyDown = (
    event: React.KeyboardEvent<HTMLTextAreaElement>,
    line: EditableLine,
  ) => {
    if (event.key === 'Escape') {
      // Keeps the dialog open: Escape undoes the draft, a second one closes.
      event.preventDefault();
      event.stopPropagation();
      discardOnBlurRef.current = true;
      failedLinesRef.current.delete(line.index);
      clearDraft(line.index);
      setLineError(line.index, null);
      event.currentTarget.blur();
      return;
    }
    // Timed lines are single lines, so Enter saves; plain text keeps its line
    // breaks and saves with Ctrl/Cmd+Enter.
    const save = editTimed
      ? event.key === 'Enter' && !event.shiftKey
      : event.key === 'Enter' && (event.ctrlKey || event.metaKey);
    if (save) {
      event.preventDefault();
      event.currentTarget.blur();
    }
  };

  // Wait for running saves; true when no draft is left unsaved, or the user
  // agrees to discard those that failed.
  const settleEdits = async (): Promise<boolean> => {
    setLeaving(true);
    try {
      await Promise.all([...pendingSavesRef.current]);
    } finally {
      setLeaving(false);
    }
    const failed = failedLinesRef.current.size;
    if (!failed) return true;
    const discard = window.confirm(
      failed === 1
        ? 'One line could not be saved. Discard your change to it?'
        : `${failed} lines could not be saved. Discard your changes to them?`,
    );
    if (discard) failedLinesRef.current.clear();
    return discard;
  };

  const handleToggleEditing = async () => {
    if (!isEditing) {
      setEditing(true);
      return;
    }
    if (!(await settleEdits())) return;
    // Editing again loads the lines afresh, with others' edits.
    setEditLines(null);
    setDrafts({});
    setLineErrors({});
    setEditing(false);
  };

  const handleClose = async () => {
    if (isEditing && !(await settleEdits())) return;
    onClose();
  };

  const handleLineBlur = (event: React.FocusEvent<HTMLTextAreaElement>, line: EditableLine) => {
    setFocusedLine(null);
    if (discardOnBlurRef.current) {
      discardOnBlurRef.current = false;
      return;
    }
    void saveLine(line, event.currentTarget.value);
  };

  const transcriptStats = (() => {
    if (entry.transcript_words && entry.transcript_words.length > 0) {
      return `${entry.transcript_words.length.toLocaleString()} words`;
    }
    if (entry.transcript_segments && entry.transcript_segments.length > 0) {
      return `${entry.transcript_segments.length.toLocaleString()} segments`;
    }
    return null;
  })();

  return (
    <Transition show={isOpen} as={Fragment}>
      <Dialog as="div" className="relative z-50" onClose={() => void handleClose()}>
        <Transition.Child
          as={Fragment}
          enter="ease-out duration-150"
          enterFrom="opacity-0"
          enterTo="opacity-100"
          leave="ease-in duration-100"
          leaveFrom="opacity-100"
          leaveTo="opacity-0"
        >
          <div className="fixed inset-0 bg-black/50" />
        </Transition.Child>

        <div className="fixed inset-0 overflow-y-auto">
          <div className="flex min-h-full items-end justify-center sm:items-center sm:p-4">
            <Transition.Child
              as={Fragment}
              enter="ease-out duration-150"
              enterFrom="opacity-0 scale-95"
              enterTo="opacity-100 scale-100"
              leave="ease-in duration-100"
              leaveFrom="opacity-100 scale-100"
              leaveTo="opacity-0 scale-95"
            >
              <Dialog.Panel className="flex max-h-[90vh] w-full flex-col rounded-t-xl bg-white shadow-2xl sm:max-h-[85vh] sm:max-w-3xl sm:rounded-xl">
                <div className="flex items-start justify-between border-b border-gray-200 px-5 py-4">
                  <div className="min-w-0">
                    <Dialog.Title className="text-lg font-semibold text-gray-900">
                      {entry.has_audio ? 'Audio player' : 'Transcript'}
                      {entry.transcript_edited && (
                        <span
                          className="ml-2 inline-flex items-center rounded-full border border-amber-200 bg-amber-50 px-2 py-0.5 align-middle text-xs font-medium text-amber-700"
                          title="The transcript has manual corrections"
                        >
                          Edited
                        </span>
                      )}
                    </Dialog.Title>
                    <p className="mt-0.5 truncate text-sm text-gray-500" title={entry.title}>
                      {entry.title}
                      {transcriptStats && (
                        <span className="ml-2 text-gray-400">• {transcriptStats}</span>
                      )}
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => void handleClose()}
                    className="ml-3 rounded-md p-2 text-gray-400 transition-colors hover:bg-gray-100 hover:text-gray-600"
                    aria-label={entry.has_audio ? 'Close audio player' : 'Close transcript'}
                  >
                    <X className="h-5 w-5" />
                  </button>
                </div>

                <div className="flex flex-col gap-3 border-b border-gray-200 bg-gray-50 px-5 py-3">
                  {!entry.has_audio ? (
                    isEditing ? null : (
                      <div className="flex items-start gap-2 rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-700">
                        <AlertCircle className="mt-0.5 h-4 w-4 flex-shrink-0" />
                        <span>Audio is not available for this entry yet.</span>
                      </div>
                    )
                  ) : audioError ? (
                    <div className="flex items-start gap-2 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
                      <AlertCircle className="mt-0.5 h-4 w-4 flex-shrink-0" />
                      <span>{audioError}</span>
                    </div>
                  ) : isLoadingAudio && !audioUrl ? (
                    <div className="flex items-center gap-2 text-sm text-gray-500">
                      <Loader2 className="h-4 w-4 animate-spin" />
                      Loading audio…
                    </div>
                  ) : (
                    <audio
                      ref={audioRef}
                      src={audioUrl ?? undefined}
                      controls
                      preload="auto"
                      onTimeUpdate={handleTimeUpdate}
                      onSeeked={handleTimeUpdate}
                      className="w-full"
                    />
                  )}

                  {(hasLines || editable) && (
                    <div className="flex flex-wrap items-center justify-between gap-3">
                      {(isEditing ? editTimed : hasLines) && (
                        <button
                          type="button"
                          onClick={handleToggleAutoScroll}
                          className={`inline-flex items-center gap-2 rounded-md border px-3 py-1.5 text-sm font-medium transition-colors ${
                            autoScroll
                              ? 'border-primary-200 bg-primary-50 text-primary-700 hover:bg-primary-100'
                              : 'border-gray-300 bg-white text-gray-700 hover:bg-gray-50'
                          }`}
                          aria-pressed={autoScroll}
                          title={
                            autoScroll
                              ? 'Auto-scroll is following audio. It turns off when you scroll manually.'
                              : 'Auto-scroll is paused. Click to follow audio again.'
                          }
                        >
                          {autoScroll ? (
                            <Lock className="h-4 w-4" />
                          ) : (
                            <Unlock className="h-4 w-4" />
                          )}
                          Auto-scroll: {autoScroll ? 'on' : 'off'}
                        </button>
                      )}
                      <span className="text-xs text-gray-500">
                        {isEditing
                          ? editTimed
                            ? 'Click [time] to jump • Enter saves a line, Esc undoes it'
                            : 'Leaving a line or Ctrl+Enter saves it, Esc undoes it'
                          : hasLines && (
                              <>
                                Click [time] to jump
                                {lines[0]?.kind === 'word' && ' • hover a word for exact range'}
                              </>
                            )}
                      </span>
                      {editable && (
                        <button
                          type="button"
                          onClick={() => void handleToggleEditing()}
                          disabled={leaving}
                          className="ml-auto inline-flex min-h-10 items-center gap-2 rounded-md border border-gray-300 bg-white px-3 py-1.5 text-sm font-medium text-gray-700 transition-colors hover:bg-gray-50 disabled:opacity-60"
                          aria-pressed={isEditing}
                        >
                          {leaving ? (
                            <Loader2 className="h-4 w-4 animate-spin" />
                          ) : isEditing ? (
                            <Check className="h-4 w-4" />
                          ) : (
                            <PenLine className="h-4 w-4" />
                          )}
                          {isEditing ? 'Done editing' : 'Edit transcript'}
                        </button>
                      )}
                    </div>
                  )}
                </div>

                <div onScroll={handleTranscriptScroll} className="flex-1 overflow-y-auto px-5 py-4">
                  {isEditing ? (
                    linesError ? (
                      <div className="flex items-start gap-2 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
                        <AlertCircle className="mt-0.5 h-4 w-4 flex-shrink-0" />
                        <span className="flex-1">{linesError}</span>
                        <button
                          type="button"
                          onClick={() => void loadEditLines()}
                          className="font-medium underline"
                        >
                          Retry
                        </button>
                      </div>
                    ) : !editLines ? (
                      <div className="flex items-center gap-2 text-sm text-gray-500">
                        <Loader2 className="h-4 w-4 animate-spin" />
                        Loading transcript…
                      </div>
                    ) : (
                      <div className="space-y-1 text-sm leading-relaxed text-gray-800">
                        {linesLoading && (
                          <div className="flex items-center gap-2 text-xs text-gray-500">
                            <Loader2 className="h-3 w-3 animate-spin" />
                            Reloading…
                          </div>
                        )}
                        {editLines.map((line, position) => {
                          const isActive = editTimed && position === activeLineIndex;
                          const isSaving = !!saving[line.index];
                          const error = lineErrors[line.index];
                          const editedTitle = [
                            `Original: ${line.original_text || '(empty)'}`,
                            line.edited_by && `Edited by ${line.edited_by}`,
                            line.edited_at && new Date(line.edited_at).toLocaleString(),
                          ]
                            .filter(Boolean)
                            .join('\n');
                          return (
                            <div
                              key={line.index}
                              ref={(el) => {
                                editLineRefs.current[position] = el;
                              }}
                              className={`flex gap-3 rounded-md px-2 py-1 transition-colors ${
                                isActive ? 'bg-primary-50 ring-1 ring-primary-200' : ''
                              }`}
                            >
                              {editTimed && line.start !== null && (
                                <button
                                  type="button"
                                  onClick={() => handleSeekTo(line.start ?? 0)}
                                  disabled={!audioUrl}
                                  className="select-none whitespace-nowrap pt-1 font-mono text-xs font-semibold text-primary-600 tabular-nums hover:underline disabled:cursor-not-allowed disabled:no-underline disabled:opacity-50"
                                  title={`Jump to ${formatTimestamp(line.start)}`}
                                  aria-label={`Jump to ${formatTimestamp(line.start)}`}
                                >
                                  [{formatTimestamp(line.start)}]
                                </button>
                              )}
                              <div className="min-w-0 flex-1">
                                <LineField
                                  value={drafts[line.index] ?? line.text}
                                  onChange={(event) => {
                                    const value = event.currentTarget.value;
                                    setDrafts((prev) => ({ ...prev, [line.index]: value }));
                                  }}
                                  onFocus={() => setFocusedLine(line.index)}
                                  onBlur={(event) => handleLineBlur(event, line)}
                                  onKeyDown={(event) => handleLineKeyDown(event, line)}
                                  readOnly={isSaving}
                                  placeholder="(removed)"
                                  aria-label={
                                    editTimed && line.start !== null
                                      ? `Transcript line at ${formatTimestamp(line.start)}`
                                      : `Transcript line ${position + 1}`
                                  }
                                  aria-invalid={!!error}
                                  className={`block w-full resize-none overflow-hidden rounded border bg-transparent px-1.5 py-0.5 leading-relaxed text-gray-800 transition-colors hover:border-gray-200 focus:border-primary-300 focus:bg-white focus:outline-none focus:ring-1 focus:ring-primary-200 ${
                                    error ? 'border-red-300' : 'border-transparent'
                                  }`}
                                />
                                {error && (
                                  <p className="mt-1 px-1.5 text-xs text-red-600" role="alert">
                                    {error}
                                  </p>
                                )}
                              </div>
                              <div className="flex w-16 flex-shrink-0 items-start justify-end gap-1 pt-1">
                                {isSaving ? (
                                  <Loader2
                                    className="h-4 w-4 animate-spin text-gray-400"
                                    aria-label="Saving"
                                  />
                                ) : (
                                  line.edited && (
                                    <>
                                      <span
                                        className="rounded-full border border-amber-200 bg-amber-50 px-1.5 text-[11px] font-medium leading-4 text-amber-700"
                                        title={editedTitle}
                                      >
                                        Edited
                                      </span>
                                      <button
                                        type="button"
                                        // Keep the focus where it is: a blur
                                        // would save the field's draft first.
                                        onMouseDown={(event) => event.preventDefault()}
                                        onClick={() => {
                                          clearDraft(line.index);
                                          void saveLine(line, line.original_text);
                                        }}
                                        className="rounded p-0.5 text-gray-400 transition-colors hover:bg-gray-100 hover:text-gray-700"
                                        title={`Revert to: ${line.original_text || '(empty)'}`}
                                        aria-label="Revert line to the original text"
                                      >
                                        <Undo2 className="h-3.5 w-3.5" />
                                      </button>
                                    </>
                                  )
                                )}
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    )
                  ) : hasLines ? (
                    <div className="space-y-1 text-sm leading-relaxed text-gray-800">
                      {lines.map((line, index) => {
                        const isActive = index === activeLineIndex;
                        return (
                          <div
                            key={index}
                            ref={(el) => {
                              lineRefs.current[index] = el;
                            }}
                            className={`flex gap-3 rounded-md px-2 py-1 transition-colors ${
                              isActive ? 'bg-primary-50 ring-1 ring-primary-200' : ''
                            }`}
                          >
                            <button
                              type="button"
                              onClick={() => handleSeekTo(line.start)}
                              disabled={!audioUrl}
                              className="select-none whitespace-nowrap pt-0.5 font-mono text-xs font-semibold text-primary-600 tabular-nums hover:underline disabled:cursor-not-allowed disabled:no-underline disabled:opacity-50"
                              title={`Jump to ${formatTimestamp(line.start)}`}
                              aria-label={`Jump to ${formatTimestamp(line.start)}`}
                            >
                              [{formatTimestamp(line.start)}]
                            </button>
                            {line.kind === 'word' && line.words ? (
                              <p className="flex-1 whitespace-pre-wrap break-words">
                                {line.words.map((word, wordIndex) => {
                                  const wordIsActive =
                                    isActive &&
                                    currentTime >= word.start &&
                                    currentTime <= word.end;
                                  return (
                                    <span
                                      key={wordIndex}
                                      title={`${word.start.toFixed(3)}s – ${word.end.toFixed(3)}s`}
                                      className={`cursor-help ${
                                        wordIsActive ? 'font-semibold text-primary-700' : ''
                                      }`}
                                    >
                                      {wordIndex > 0 ? ' ' : ''}
                                      {word.word}
                                    </span>
                                  );
                                })}
                              </p>
                            ) : (
                              <p className="flex-1 whitespace-pre-wrap break-words">{line.text}</p>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  ) : hasPlainTranscript ? (
                    <div className="space-y-3">
                      <div className="rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-700">
                        Timestamps aren't available for this transcript — only the text is shown
                        below, and it can't be downloaded as subtitles. To add timestamps, use
                        “Regenerate transcript on save” in the entry's metadata.
                      </div>
                      <p className="whitespace-pre-wrap break-words text-sm leading-relaxed text-gray-800">
                        {entry.transcript}
                      </p>
                    </div>
                  ) : (
                    <div className="rounded-md border border-amber-200 bg-amber-50 px-3 py-3 text-sm text-amber-700">
                      {hasNothing && entry.has_audio
                        ? 'No transcript is available for this entry yet. You can still play the audio above.'
                        : 'No transcript is available for this entry.'}
                    </div>
                  )}
                </div>

                <div className="flex items-center justify-between gap-3 border-t border-gray-200 px-5 py-3">
                  <SubtitleDownloadButton entry={entry} />
                  <button
                    type="button"
                    onClick={() => void handleClose()}
                    className="ml-auto inline-flex items-center rounded-md border border-gray-300 bg-white px-4 py-2 text-sm font-medium text-gray-700 transition-colors hover:bg-gray-50"
                  >
                    Close
                  </button>
                </div>
              </Dialog.Panel>
            </Transition.Child>
          </div>
        </div>
      </Dialog>
    </Transition>
  );
};
