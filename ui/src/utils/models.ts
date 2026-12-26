import { Entry } from '../types';

// ASR_PROVIDER values the worker records in entries.transcription_provider
const PROVIDER_LABELS: Record<string, string> = {
  groq: 'Groq',
  whisper_asr: 'Whisper ASR',
  openai: 'OpenAI-compatible',
  cohere: 'Cohere',
  deepgram: 'Deepgram',
  elevenlabs: 'ElevenLabs',
  assemblyai: 'AssemblyAI',
};

export const providerLabel = (provider: string): string => PROVIDER_LABELS[provider] ?? provider;

/** "Groq · whisper-large-v3-turbo" for the transcript's provider and model, or null if unknown. */
export const transcribedWith = (entry: Entry): string | null => {
  const parts = [
    entry.transcription_provider ? providerLabel(entry.transcription_provider) : null,
    entry.transcription_model,
  ].filter(Boolean);
  return parts.length > 0 ? parts.join(' · ') : null;
};
