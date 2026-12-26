import { useCallback, useEffect, useState } from 'react';

import { modelApi } from '../services/api';
import { ModelChoice, ModelsResponse } from '../types';

export type ModelKind = 'llm' | 'asr';

// The lists are server configuration, the same for every user: load them once per page.
let cached: Promise<ModelsResponse | null> | null = null;

const loadModels = (): Promise<ModelsResponse | null> => {
  cached ??= modelApi.list().catch((error) => {
    // No choice to offer: requests then name no model and get the server default.
    console.error('Failed to load models:', error);
    cached = null;
    return null;
  });
  return cached;
};

/** For tests: forget the loaded lists. */
export const resetModelsCache = () => {
  cached = null;
};

/** GET /api/models, or null while loading or when it failed. */
export const useModels = (): ModelsResponse | null => {
  const [models, setModels] = useState<ModelsResponse | null>(null);
  useEffect(() => {
    let current = true;
    void loadModels().then((result) => {
      if (current) setModels(result);
    });
    return () => {
      current = false;
    };
  }, []);
  return models;
};

/** More than one thing to pick: several models, or one besides the provider's own default. */
export const hasModelChoice = (choice: ModelChoice | null | undefined): choice is ModelChoice =>
  !!choice && (choice.options.length > 1 || (choice.default === null && choice.options.length > 0));

export const isModelOffered = (choice: ModelChoice, id: string | null | undefined): id is string =>
  !!id && choice.options.some((option) => option.id === id);

/** The label an option gives a model id, or the id itself. */
export const modelLabel = (choice: ModelChoice | null | undefined, id: string): string =>
  choice?.options.find((option) => option.id === id)?.label ?? id;

const storageKey = (kind: ModelKind) => `voicevault.model.${kind}`;

const readStored = (kind: ModelKind): string | null => {
  try {
    return localStorage.getItem(storageKey(kind));
  } catch {
    return null;
  }
};

const writeStored = (kind: ModelKind, id: string | null) => {
  try {
    if (id) localStorage.setItem(storageKey(kind), id);
    else localStorage.removeItem(storageKey(kind));
  } catch {
    // Private mode or storage full: the choice lasts for this page only.
  }
};

/**
 * The model the user last picked for chats (`llm`) or transcriptions (`asr`), kept across
 * sessions in localStorage. Falls back to the server default when nothing was picked or the
 * pick is no longer offered. `choice` is null while the lists load or when there is nothing
 * to choose; `model` is then null (send no model).
 */
export const useModelPreference = (kind: ModelKind) => {
  const models = useModels();
  const offered = models?.[kind];
  const choice = hasModelChoice(offered) ? offered : null;
  const [picked, setPicked] = useState<string | null | undefined>(undefined);
  const wanted = picked === undefined ? readStored(kind) : picked;
  const model = choice ? (isModelOffered(choice, wanted) ? wanted : choice.default) : null;
  const setModel = useCallback(
    (id: string | null) => {
      setPicked(id);
      writeStored(kind, id);
    },
    [kind],
  );
  return { models, choice, model, setModel };
};
