import React, { useEffect, useState } from 'react';
import { RefreshCw } from 'lucide-react';
import { entryApi } from '../services/api';
import { Entry } from '../types';
import { hasModelChoice, isModelOffered, useModels } from '../hooks/useModels';
import { errorFrom } from '../utils/errors';
import { transcribedWith } from '../utils/models';
import { LanguageSelect } from './LanguageSelect';
import { ModelSelect } from './ModelSelect';
import { Button } from './ui/Button';
import { Modal } from './ui/Modal';

const TITLE_MAX = 255;
const SPEAKERS_MAX = 2000;
const ADDITIONAL_CONTEXT_MAX = 5000;

interface EntryMetadataModalProps {
  entry: Entry;
  isOpen: boolean;
  onClose: () => void;
  onSaved: (entry: Entry) => void;
}

export const EntryMetadataModal: React.FC<EntryMetadataModalProps> = ({
  entry,
  isOpen,
  onClose,
  onSaved,
}) => {
  const [title, setTitle] = useState(entry.title);
  const [speakers, setSpeakers] = useState(entry.speakers ?? '');
  const [additionalContext, setAdditionalContext] = useState(entry.additional_context ?? '');
  const [language, setLanguage] = useState<string | null>(entry.language ?? null);
  const [languageTouched, setLanguageTouched] = useState(false);
  const [regenerateTranscript, setRegenerateTranscript] = useState(false);
  // The model to transcribe with again; starts as the one this entry asked for
  const [asrModel, setAsrModel] = useState<string | null>(entry.asr_model ?? null);
  const models = useModels();
  const asrChoice = hasModelChoice(models?.asr) ? models.asr : null;
  const currentTranscription = entry.transcript ? transcribedWith(entry) : null;
  const [isSaving, setIsSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Retranscription only makes sense if the audio is in S3 and the worker
  // isn't already busy with this entry.
  const isProcessing = entry.status === 'NEW' || entry.status === 'IN_PROGRESS';
  const canRegenerate = entry.has_audio && !isProcessing;

  useEffect(() => {
    if (isOpen) {
      setTitle(entry.title);
      setSpeakers(entry.speakers ?? '');
      setAdditionalContext(entry.additional_context ?? '');
      setLanguage(entry.language ?? null);
      setLanguageTouched(false);
      setRegenerateTranscript(false);
      setAsrModel(entry.asr_model ?? null);
      setError(null);
    }
  }, [isOpen, entry]);

  const trimmedTitle = title.trim();
  const trimmedSpeakers = speakers.trim();
  const trimmedContext = additionalContext.trim();
  const titleEmpty = trimmedTitle.length === 0;
  const titleOverLimit = title.length > TITLE_MAX;
  const speakersOverLimit = speakers.length > SPEAKERS_MAX;
  const contextOverLimit = additionalContext.length > ADDITIONAL_CONTEXT_MAX;
  const canSubmit =
    !titleEmpty && !titleOverLimit && !speakersOverLimit && !contextOverLimit && !isSaving;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();

    if (titleEmpty) {
      setError('Title cannot be empty.');
      return;
    }

    if (titleOverLimit || speakersOverLimit || contextOverLimit) {
      setError('One of the fields exceeds its maximum length.');
      return;
    }

    setIsSaving(true);
    setError(null);
    const regenerate = regenerateTranscript && canRegenerate;
    try {
      const updated = await entryApi.updateMetadata(entry.id, {
        title: trimmedTitle,
        speakers: trimmedSpeakers || undefined,
        additional_context: trimmedContext || undefined,
        language: languageTouched ? language : undefined,
        language_set: languageTouched || undefined,
        regenerate_transcript: regenerate || undefined,
        // A model no longer offered is shown, and sent, as the default
        asr_model:
          regenerate && asrChoice && isModelOffered(asrChoice, asrModel) ? asrModel : undefined,
      });
      onSaved(updated);
      onClose();
    } catch (err: unknown) {
      const message = err instanceof Error ? err.message : 'Failed to save metadata.';
      setError(errorFrom(err, message));
    } finally {
      setIsSaving(false);
    }
  };

  return (
    <Modal
      open={isOpen}
      onClose={onClose}
      title="Edit entry details"
      size="2xl"
      locked={isSaving}
      closeLabel="Close metadata editor"
      onSubmit={handleSubmit}
      bodyClassName="min-h-0 flex-1 space-y-5 overflow-y-auto px-4 py-4 sm:px-6"
      footer={
        <>
          <Button onClick={onClose} disabled={isSaving}>
            Cancel
          </Button>
          <Button type="submit" variant="primary" disabled={!canSubmit} loading={isSaving}>
            Save changes
          </Button>
        </>
      }
    >
      <p className="text-sm text-gray-600">
        Speakers and additional context are forwarded to the AI as part of the system prompt during
        chats and summaries.
      </p>

      <div>
        <label htmlFor="entry-title" className="block text-sm font-medium text-gray-700">
          Title
        </label>
        <input
          id="entry-title"
          type="text"
          value={title}
          onChange={(event) => setTitle(event.target.value)}
          maxLength={TITLE_MAX + 100}
          className="mt-1 block w-full rounded-md border border-gray-300 px-3 py-2 text-sm shadow-sm focus:border-primary-500 focus:outline-none focus:ring-1 focus:ring-primary-500"
        />
        <div className="mt-1 flex items-center justify-between text-xs">
          <span className={titleEmpty ? 'font-medium text-red-600' : 'text-gray-500'}>
            {titleEmpty ? 'Title is required.' : 'The display name for this entry.'}
          </span>
          <span className={titleOverLimit ? 'font-medium text-red-600' : 'text-gray-400'}>
            {title.length}/{TITLE_MAX}
          </span>
        </div>
      </div>

      <div>
        <label htmlFor="entry-speakers" className="block text-sm font-medium text-gray-700">
          Speakers
        </label>
        <textarea
          id="entry-speakers"
          value={speakers}
          onChange={(event) => setSpeakers(event.target.value)}
          placeholder="e.g. Alice (host), Bob (guest engineer)"
          rows={3}
          maxLength={SPEAKERS_MAX + 100}
          className="mt-1 block w-full rounded-md border border-gray-300 px-3 py-2 text-sm shadow-sm focus:border-primary-500 focus:outline-none focus:ring-1 focus:ring-primary-500"
        />
        <div className="mt-1 flex items-center justify-between text-xs">
          <span className="text-gray-500">
            List the people on the recording, one per line or comma-separated.
          </span>
          <span className={speakersOverLimit ? 'font-medium text-red-600' : 'text-gray-400'}>
            {speakers.length}/{SPEAKERS_MAX}
          </span>
        </div>
      </div>

      <div>
        <label
          htmlFor="entry-additional-context"
          className="block text-sm font-medium text-gray-700"
        >
          Additional context
        </label>
        <textarea
          id="entry-additional-context"
          value={additionalContext}
          onChange={(event) => setAdditionalContext(event.target.value)}
          placeholder="Any background that helps the AI understand this recording — meeting agenda, jargon, project name, etc."
          rows={6}
          maxLength={ADDITIONAL_CONTEXT_MAX + 100}
          className="mt-1 block w-full rounded-md border border-gray-300 px-3 py-2 text-sm shadow-sm focus:border-primary-500 focus:outline-none focus:ring-1 focus:ring-primary-500"
        />
        <div className="mt-1 flex items-center justify-between text-xs">
          <span className="text-gray-500">Plain text. Markdown is fine but not rendered.</span>
          <span className={contextOverLimit ? 'font-medium text-red-600' : 'text-gray-400'}>
            {additionalContext.length}/{ADDITIONAL_CONTEXT_MAX}
          </span>
        </div>
      </div>

      <div>
        <label htmlFor="entry-language" className="block text-sm font-medium text-gray-700">
          Audio language
        </label>
        <LanguageSelect
          id="entry-language"
          value={language}
          onChange={(value) => {
            setLanguage(value);
            setLanguageTouched(true);
          }}
          disabled={isSaving}
          className="mt-1"
        />
        <p className="mt-1 text-xs text-gray-500">
          Used by the ASR provider on the next transcription. Tick &ldquo;Regenerate
          transcript&rdquo; below to re-run ASR with this language now.
        </p>
      </div>

      <div className="rounded-md border border-gray-200 bg-gray-50 p-3">
        <label
          className={`flex items-start gap-2 text-sm ${
            canRegenerate ? 'cursor-pointer text-gray-700' : 'cursor-not-allowed text-gray-400'
          }`}
        >
          <input
            type="checkbox"
            checked={regenerateTranscript && canRegenerate}
            disabled={!canRegenerate || isSaving}
            onChange={(event) => setRegenerateTranscript(event.target.checked)}
            className="mt-0.5 h-4 w-4 rounded border-gray-300 text-primary-600 focus:ring-primary-500 disabled:opacity-50"
          />
          <span className="flex-1">
            <span className="inline-flex items-center gap-1.5 font-medium">
              <RefreshCw className="h-3.5 w-3.5" />
              Regenerate transcript on save
            </span>
            <span className="mt-1 block text-xs">
              {!entry.has_audio
                ? 'No audio available — there is nothing to transcribe.'
                : isProcessing
                  ? 'This entry is already queued or being processed.'
                  : 'Replaces the existing transcript by re-running the ASR pipeline. Useful after a model or feature change.'}
            </span>
            {currentTranscription && (
              <span className="mt-1 block text-xs text-gray-500">
                Current transcript: {currentTranscription}
              </span>
            )}
          </span>
        </label>
        {regenerateTranscript && canRegenerate && asrChoice && (
          <div className="mt-3 pl-6">
            <label
              htmlFor="entry-regenerate-model"
              className="block text-xs font-medium text-gray-700"
            >
              Transcription model
            </label>
            <ModelSelect
              id="entry-regenerate-model"
              choice={asrChoice}
              value={asrModel}
              onChange={setAsrModel}
              disabled={isSaving}
              className="mt-1 block w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm shadow-sm focus:border-primary-500 focus:outline-none focus:ring-1 focus:ring-primary-500"
              describe
            />
          </div>
        )}
      </div>

      {error && (
        <div
          role="alert"
          className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700"
        >
          {error}
        </div>
      )}
    </Modal>
  );
};
