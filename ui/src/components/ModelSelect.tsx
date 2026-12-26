import React from 'react';

import { isModelOffered } from '../hooks/useModels';
import { ModelChoice } from '../types';

interface ModelSelectProps {
  id: string;
  choice: ModelChoice;
  // null: the server default
  value: string | null;
  onChange: (value: string | null) => void;
  disabled?: boolean;
  className?: string;
  // Show the selected model's description under the field
  describe?: boolean;
}

const SERVER_DEFAULT = '';

/** One of the models GET /api/models offers; the server default is marked. */
export const ModelSelect: React.FC<ModelSelectProps> = ({
  id,
  choice,
  value,
  onChange,
  disabled,
  className,
  describe = false,
}) => {
  const selected = isModelOffered(choice, value) ? value : (choice.default ?? SERVER_DEFAULT);
  const description = choice.options.find((option) => option.id === selected)?.description;
  const described = describe && !!description;
  return (
    <>
      <select
        id={id}
        value={selected}
        onChange={(event) => onChange(event.target.value || null)}
        disabled={disabled}
        title={description ?? undefined}
        aria-describedby={described ? `${id}-description` : undefined}
        className={className}
      >
        {choice.default === null && <option value={SERVER_DEFAULT}>Server default</option>}
        {choice.options.map((option) => (
          <option key={option.id} value={option.id}>
            {option.id === choice.default ? `${option.label} (default)` : option.label}
          </option>
        ))}
      </select>
      {described && (
        <p id={`${id}-description`} className="mt-1 text-xs text-gray-500">
          {description}
        </p>
      )}
    </>
  );
};
