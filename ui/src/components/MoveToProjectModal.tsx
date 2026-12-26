import React, { useState } from 'react';
import axios from 'axios';
import { Check, FolderInput, Search } from 'lucide-react';

import { Entry, Project, roleAtLeast } from '../types';
import { Button } from './ui/Button';
import { Modal } from './ui/Modal';

interface MoveToProjectModalProps {
  entry: Entry;
  projects: Project[];
  isOpen: boolean;
  onClose: () => void;
  onMove: (entry: Entry, projectId: string | null) => Promise<void>;
}

export const MoveToProjectModal: React.FC<MoveToProjectModalProps> = ({
  entry,
  projects,
  isOpen,
  onClose,
  onMove,
}) => {
  const currentId = entry.project_id ?? null;
  const [search, setSearch] = useState('');
  const [selectedId, setSelectedId] = useState<string | null>(currentId);
  const [isMoving, setIsMoving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const moveTargets = projects.filter((p) => roleAtLeast(p.my_role, 'editor'));
  const query = search.trim().toLowerCase();
  const filteredTargets = query
    ? moveTargets.filter((p) => p.name.toLowerCase().includes(query))
    : moveTargets;
  const canMove = !isMoving && selectedId !== currentId;

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!canMove) return;
    setIsMoving(true);
    setError(null);
    try {
      await onMove(entry, selectedId);
      onClose();
    } catch (err) {
      console.error('Failed to move entry:', err);
      const detail = axios.isAxiosError(err) ? err.response?.data?.detail : undefined;
      setError(detail || 'Failed to move entry. Please try again.');
    } finally {
      setIsMoving(false);
    }
  };

  const renderRow = (id: string | null, label: string) => {
    const isSelected = selectedId === id;
    const isCurrent = currentId === id;
    return (
      <button
        key={id ?? '__private__'}
        type="button"
        onClick={() => setSelectedId(id)}
        disabled={isMoving}
        aria-pressed={isSelected}
        className={`flex min-h-11 w-full items-center justify-between gap-2 rounded-control px-3 py-2 text-left sm:min-h-0 text-sm transition-colors disabled:opacity-50 ${
          isSelected
            ? 'bg-primary-50 font-medium text-primary-700'
            : 'text-gray-700 hover:bg-gray-50'
        }`}
      >
        <span className="flex min-w-0 items-center gap-2">
          {isSelected ? (
            <Check className="h-4 w-4 flex-shrink-0" />
          ) : (
            <span className="w-4 flex-shrink-0" aria-hidden="true" />
          )}
          <span className="truncate">{label}</span>
        </span>
        {isCurrent && (
          <span className="flex-shrink-0 rounded-full bg-gray-100 px-2 py-0.5 text-xs text-gray-500">
            current
          </span>
        )}
      </button>
    );
  };

  return (
    <Modal
      open={isOpen}
      onClose={onClose}
      title="Move to project"
      description={
        <span className="block truncate" title={entry.title}>
          {entry.title}
        </span>
      }
      icon={FolderInput}
      size="md"
      locked={isMoving}
      onSubmit={handleSubmit}
      bodyClassName="space-y-3 px-4 py-4 sm:px-6"
      footer={
        <>
          <Button variant="ghost" onClick={onClose} disabled={isMoving}>
            Cancel
          </Button>
          <Button type="submit" variant="primary" disabled={!canMove} loading={isMoving}>
            {isMoving ? 'Moving...' : 'Move'}
          </Button>
        </>
      }
    >
      <div className="relative">
        <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-gray-400" />
        <input
          type="text"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          className="w-full rounded-control border border-gray-300 py-2 pl-9 pr-3 text-sm focus:border-primary-500 focus:outline-none focus:ring-primary-500"
          placeholder="Search projects..."
          aria-label="Search projects"
          data-autofocus
          disabled={isMoving}
        />
      </div>

      <div className="max-h-60 space-y-0.5 overflow-y-auto rounded-control border border-gray-200 p-1">
        {renderRow(null, 'Private (only me)')}
        {filteredTargets.map((target) => renderRow(target.id, target.name))}
        {filteredTargets.length === 0 && (
          <p className="px-3 py-2 text-sm text-gray-400">No matching projects</p>
        )}
      </div>

      {error && (
        <div className="rounded-control border border-danger-200 bg-danger-50 px-3 py-2 text-sm text-danger-700">
          {error}
        </div>
      )}
    </Modal>
  );
};
