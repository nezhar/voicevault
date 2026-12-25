import React, { Fragment, useState } from 'react';
import axios from 'axios';
import { Dialog, Transition } from '@headlessui/react';
import { Upload, Link, Loader2, X, FileText } from 'lucide-react';
import { entryApi } from '../services/api';
import { Capability, Entry, Project, roleAtLeast } from '../types';
import { useCan } from '../hooks/useCan';
import { LanguageSelect } from './LanguageSelect';

interface EntryFormProps {
  projects: Project[];
  initialProjectId?: string;
  onEntryCreated: (entry: Entry) => void;
  onClose: () => void;
}

type SubmissionType = 'url' | 'upload' | 'transcript';

const SUBMISSION_CAPABILITY: Record<SubmissionType, Capability> = {
  upload: 'entries.upload',
  url: 'entries.import_url',
  transcript: 'entries.import_transcript',
};

const ACCEPTED_EXTENSIONS = ['mp3', 'wav', 'm4a', 'flac', 'ogg', 'opus', 'mp4', 'mpeg', 'webm'];
const ACCEPTED_FORMATS_LABEL = 'MP3, WAV, M4A, FLAC, OGG, OPUS, MP4, MPEG, WEBM';

const textField =
  'w-full px-3 py-2 border border-gray-300 rounded-md shadow-sm focus:outline-none focus:ring-primary-500 focus:border-primary-500';
// Stacked, full-width rows that are easy to tap on phones; inline radios from sm up.
const submissionOption =
  'flex min-h-11 items-center rounded-lg border border-gray-200 px-3 sm:min-h-0 sm:border-0 sm:px-0';

const isSupportedAudioOrVideo = (candidate: File): boolean => {
  if (candidate.type.startsWith('audio/') || candidate.type.startsWith('video/')) {
    return true;
  }
  const extension = candidate.name.split('.').pop()?.toLowerCase();
  return extension ? ACCEPTED_EXTENSIONS.includes(extension) : false;
};

export const EntryForm: React.FC<EntryFormProps> = ({
  projects,
  initialProjectId,
  onEntryCreated,
  onClose,
}) => {
  const can = useCan();
  const editableProjects = projects.filter((p) => roleAtLeast(p.my_role, 'editor'));
  const [submissionType, setSubmissionType] = useState<SubmissionType>(
    () =>
      (['upload', 'url', 'transcript'] as SubmissionType[]).find((type) =>
        can(SUBMISSION_CAPABILITY[type], initialProjectId),
      ) ?? 'upload',
  );
  const [title, setTitle] = useState('');
  const [url, setUrl] = useState('');
  const [transcript, setTranscript] = useState('');
  const [file, setFile] = useState<File | null>(null);
  const [language, setLanguage] = useState<string | null>(null);
  const [projectId, setProjectId] = useState<string>(
    initialProjectId && editableProjects.some((p) => p.id === initialProjectId)
      ? initialProjectId
      : '',
  );
  const allowedType = (type: SubmissionType) => can(SUBMISSION_CAPABILITY[type], projectId || null);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [isDragging, setIsDragging] = useState(false);

  const getTranscriptFallbackTitle = (rawTranscript: string) => {
    const firstLine = rawTranscript
      .split('\n')
      .map((line) => line.trim())
      .find(Boolean);

    if (!firstLine) {
      return 'Transcript entry';
    }

    return firstLine.slice(0, 60);
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setIsSubmitting(true);

    try {
      let entry: Entry;

      if (submissionType === 'url') {
        if (!url.trim()) {
          throw new Error('URL is required');
        }
        entry = await entryApi.createFromUrl({
          title: title.trim() || new URL(url).hostname,
          source_url: url.trim(),
          language: language ?? undefined,
          project_id: projectId || null,
        });
      } else if (submissionType === 'transcript') {
        if (!transcript.trim()) {
          throw new Error('Transcript text is required');
        }
        entry = await entryApi.createFromTranscript({
          title: title.trim() || getTranscriptFallbackTitle(transcript),
          transcript: transcript.trim(),
          language: language ?? undefined,
          project_id: projectId || null,
        });
      } else {
        if (!file) {
          throw new Error('File is required');
        }
        entry = await entryApi.uploadFile(
          title.trim() || file.name,
          file,
          language,
          projectId || null,
        );
      }

      onEntryCreated(entry);

      setTitle('');
      setUrl('');
      setTranscript('');
      setFile(null);
      setLanguage(null);
      setProjectId('');
      onClose();
    } catch (err) {
      const detail = axios.isAxiosError(err) ? err.response?.data?.detail : undefined;
      const message = err instanceof Error ? err.message : undefined;
      setError(detail || message || 'An error occurred');
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const selectedFile = e.target.files?.[0];
    if (selectedFile) {
      setFile(selectedFile);
      if (!title.trim()) {
        setTitle(selectedFile.name.replace(/\.[^/.]+$/, ''));
      }
    }
  };

  const handleDragOver = (e: React.DragEvent<HTMLDivElement>) => {
    if (isSubmitting) return;
    e.preventDefault();
    e.stopPropagation();
    e.dataTransfer.dropEffect = 'copy';
    if (!isDragging) setIsDragging(true);
  };

  const handleDragLeave = (e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragging(false);
  };

  const handleDrop = (e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragging(false);
    if (isSubmitting) return;

    const droppedFile = e.dataTransfer.files?.[0];
    if (!droppedFile) return;

    if (!isSupportedAudioOrVideo(droppedFile)) {
      setFile(null);
      setError(
        `"${droppedFile.name}" is not a supported format. Supported formats: ${ACCEPTED_FORMATS_LABEL}.`,
      );
      return;
    }

    setError(null);
    setFile(droppedFile);
    if (!title.trim()) {
      setTitle(droppedFile.name.replace(/\.[^/.]+$/, ''));
    }
  };

  return (
    <Transition appear show as={Fragment}>
      <Dialog as="div" className="relative z-50" onClose={isSubmitting ? () => {} : onClose}>
        <Transition.Child
          as={Fragment}
          enter="ease-out duration-200"
          enterFrom="opacity-0"
          enterTo="opacity-100"
          leave="ease-in duration-150"
          leaveFrom="opacity-100"
          leaveTo="opacity-0"
        >
          <div className="fixed inset-0 bg-black/50" />
        </Transition.Child>

        <div className="fixed inset-0 overflow-y-auto sm:p-4">
          <div className="flex min-h-full items-end justify-center sm:items-center">
            <Transition.Child
              as={Fragment}
              enter="ease-out duration-200"
              enterFrom="opacity-0 scale-95"
              enterTo="opacity-100 scale-100"
              leave="ease-in duration-150"
              leaveFrom="opacity-100 scale-100"
              leaveTo="opacity-0 scale-95"
            >
              <Dialog.Panel className="w-full rounded-t-xl bg-white p-4 shadow-xl sm:max-w-2xl sm:rounded-xl sm:p-6">
                <div className="mb-4 flex items-start justify-between gap-3 sm:mb-6">
                  <div>
                    <Dialog.Title className="text-xl font-bold text-gray-900 sm:text-2xl">
                      Add New Entry
                    </Dialog.Title>
                    <p className="mt-1 text-sm text-gray-500">
                      Upload a file, submit a URL, or paste a transcript you already have.
                    </p>
                  </div>
                  <button
                    onClick={onClose}
                    disabled={isSubmitting}
                    className="-mr-2 -mt-2 flex min-h-11 min-w-11 shrink-0 items-center justify-center rounded-md text-gray-400 transition-colors hover:bg-gray-100 hover:text-gray-600 disabled:cursor-not-allowed disabled:opacity-50"
                    aria-label="Close add entry dialog"
                  >
                    <X className="h-5 w-5" />
                  </button>
                </div>

                <div className="mb-4 sm:mb-6">
                  <div className="grid gap-2 sm:flex sm:flex-wrap sm:gap-6">
                    <label className={submissionOption}>
                      <input
                        type="radio"
                        value="upload"
                        disabled={!allowedType('upload')}
                        checked={submissionType === 'upload'}
                        onChange={(e) => setSubmissionType(e.target.value as SubmissionType)}
                        className="h-4 w-4 text-primary-600 border-gray-300 focus:ring-primary-500"
                      />
                      <Upload className="ml-2 h-5 w-5 text-gray-500" />
                      <span className="ml-2 text-sm font-medium text-gray-700">Upload File</span>
                      <span className="ml-2 text-xs text-green-600 font-medium">(Recommended)</span>
                    </label>

                    <label className={submissionOption}>
                      <input
                        type="radio"
                        value="url"
                        disabled={!allowedType('url')}
                        checked={submissionType === 'url'}
                        onChange={(e) => setSubmissionType(e.target.value as SubmissionType)}
                        className="h-4 w-4 text-primary-600 border-gray-300 focus:ring-primary-500"
                      />
                      <Link className="ml-2 h-5 w-5 text-gray-500" />
                      <span className="ml-2 text-sm font-medium text-gray-700">From URL</span>
                    </label>

                    <label className={submissionOption}>
                      <input
                        type="radio"
                        value="transcript"
                        disabled={!allowedType('transcript')}
                        checked={submissionType === 'transcript'}
                        onChange={(e) => setSubmissionType(e.target.value as SubmissionType)}
                        className="h-4 w-4 text-primary-600 border-gray-300 focus:ring-primary-500"
                      />
                      <FileText className="ml-2 h-5 w-5 text-gray-500" />
                      <span className="ml-2 text-sm font-medium text-gray-700">Transcript</span>
                    </label>
                  </div>
                </div>

                <form onSubmit={handleSubmit} className="space-y-4">
                  <div>
                    <label htmlFor="title" className="block text-sm font-medium text-gray-700 mb-1">
                      Title
                    </label>
                    <input
                      type="text"
                      id="title"
                      value={title}
                      onChange={(e) => setTitle(e.target.value)}
                      placeholder="Enter a title for your entry"
                      className={textField}
                    />
                  </div>

                  {submissionType !== 'transcript' && (
                    <div>
                      <label
                        htmlFor="entry-language"
                        className="block text-sm font-medium text-gray-700 mb-1"
                      >
                        Audio language
                      </label>
                      <LanguageSelect
                        id="entry-language"
                        value={language}
                        onChange={setLanguage}
                        disabled={isSubmitting}
                      />
                      <p className="mt-1 text-xs text-gray-500">
                        Auto-detect works for most recordings. Set explicitly if the audio is in a
                        single known language to improve accuracy.
                      </p>
                    </div>
                  )}

                  {submissionType === 'url' && (
                    <div>
                      <label htmlFor="url" className="block text-sm font-medium text-gray-700 mb-1">
                        URL <span className="text-red-500">*</span>
                      </label>
                      <input
                        type="url"
                        id="url"
                        value={url}
                        onChange={(e) => setUrl(e.target.value)}
                        placeholder="https://vimeo.com/video-id or https://soundcloud.com/..."
                        required
                        className={textField}
                      />
                      <div className="mt-1 space-y-1">
                        <p className="text-sm text-green-600">
                          ✓ Best: Vimeo, SoundCloud, direct links
                        </p>
                        <p className="text-sm text-amber-600">
                          ⚠️ YouTube may require authentication (use file upload instead)
                        </p>
                      </div>
                    </div>
                  )}

                  {submissionType === 'upload' && (
                    <div>
                      <label
                        htmlFor="file"
                        className="block text-sm font-medium text-gray-700 mb-1"
                      >
                        File <span className="text-red-500">*</span>
                      </label>
                      <div
                        onDragOver={handleDragOver}
                        onDragEnter={handleDragOver}
                        onDragLeave={handleDragLeave}
                        onDrop={handleDrop}
                        aria-label="File drop zone"
                        className={`mt-1 flex justify-center px-4 pt-5 pb-6 border-2 border-dashed rounded-md transition-colors sm:px-6 ${
                          isDragging
                            ? 'border-primary-500 bg-primary-50'
                            : 'border-gray-300 hover:border-primary-400'
                        }`}
                      >
                        <div className="space-y-1 text-center">
                          <Upload className="mx-auto h-12 w-12 text-gray-400" />
                          <div className="flex flex-wrap justify-center text-sm text-gray-600">
                            <label
                              htmlFor="file"
                              className="relative cursor-pointer bg-white rounded-md font-medium text-primary-600 hover:text-primary-500 focus-within:outline-none focus-within:ring-2 focus-within:ring-offset-2 focus-within:ring-primary-500"
                            >
                              <span>Upload a file</span>
                              <input
                                id="file"
                                type="file"
                                className="sr-only"
                                accept="audio/*,video/*,.mp3,.wav,.m4a,.flac,.ogg,.opus,.mp4,.mpeg,.webm"
                                onChange={handleFileChange}
                              />
                            </label>
                            <p className="pl-1">or drag and drop</p>
                          </div>
                          <p className="text-xs text-gray-500">
                            MP3, WAV, M4A, FLAC, OGG, OPUS, MP4, MPEG, WEBM
                          </p>
                          {file && (
                            <p className="break-all text-sm text-primary-600 font-medium">
                              Selected: {file.name}
                            </p>
                          )}
                        </div>
                      </div>
                    </div>
                  )}

                  {submissionType === 'transcript' && (
                    <div>
                      <label
                        htmlFor="transcript"
                        className="block text-sm font-medium text-gray-700 mb-1"
                      >
                        Transcript text <span className="text-red-500">*</span>
                      </label>
                      <textarea
                        id="transcript"
                        value={transcript}
                        onChange={(e) => setTranscript(e.target.value)}
                        rows={10}
                        required
                        placeholder="Paste your existing transcript here"
                        className={textField}
                      />
                      <p className="mt-1 text-sm text-gray-500">
                        This creates a ready-to-chat entry immediately, without audio processing.
                      </p>
                    </div>
                  )}

                  <div>
                    <label
                      htmlFor="entry-project"
                      className="block text-sm font-medium text-gray-700 mb-1"
                    >
                      Project
                    </label>
                    <select
                      id="entry-project"
                      value={projectId}
                      onChange={(e) => setProjectId(e.target.value)}
                      disabled={isSubmitting}
                      className={textField}
                    >
                      <option value="">Private (only me)</option>
                      {editableProjects.map((project) => (
                        <option key={project.id} value={project.id}>
                          {project.name}
                        </option>
                      ))}
                    </select>
                  </div>

                  {error && (
                    <div className="p-3 text-sm text-red-600 bg-red-50 border border-red-200 rounded-md">
                      {error}
                    </div>
                  )}

                  <button
                    type="submit"
                    disabled={isSubmitting}
                    className="flex min-h-11 w-full items-center justify-center rounded-md border border-transparent bg-primary-600 px-4 py-2 text-sm font-medium text-white shadow-sm hover:bg-primary-700 focus:outline-none focus:ring-2 focus:ring-primary-500 focus:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    {isSubmitting ? (
                      <>
                        <Loader2 className="animate-spin -ml-1 mr-3 h-5 w-5" />
                        Processing...
                      </>
                    ) : (
                      'Create Entry'
                    )}
                  </button>
                </form>
              </Dialog.Panel>
            </Transition.Child>
          </div>
        </div>
      </Dialog>
    </Transition>
  );
};
