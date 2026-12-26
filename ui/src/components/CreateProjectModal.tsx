import React, { useState } from 'react';
import axios from 'axios';
import { FolderPlus } from 'lucide-react';

import { projectApi } from '../services/api';
import { Project } from '../types';
import { Button } from './ui/Button';
import { Modal } from './ui/Modal';

interface CreateProjectModalProps {
  isOpen: boolean;
  onClose: () => void;
  onCreated: (project: Project) => void;
}

export const CreateProjectModal: React.FC<CreateProjectModalProps> = ({
  isOpen,
  onClose,
  onCreated,
}) => {
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!name.trim()) {
      setError('Project name is required.');
      return;
    }

    setIsSubmitting(true);
    setError(null);
    try {
      const project = await projectApi.create({
        name: name.trim(),
        description: description.trim() || null,
      });
      setName('');
      setDescription('');
      onCreated(project);
      onClose();
    } catch (err) {
      console.error('Failed to create project:', err);
      const detail = axios.isAxiosError(err) ? err.response?.data?.detail : undefined;
      setError(detail || 'Failed to create project. Please try again.');
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <Modal
      open={isOpen}
      onClose={onClose}
      title="New project"
      description="Share entries with your team"
      icon={FolderPlus}
      size="md"
      locked={isSubmitting}
      onSubmit={handleSubmit}
      bodyClassName="space-y-4 px-4 py-4 sm:px-6"
      footer={
        <>
          <Button variant="ghost" onClick={onClose} disabled={isSubmitting}>
            Cancel
          </Button>
          <Button type="submit" variant="primary" loading={isSubmitting} disabled={!name.trim()}>
            Create
          </Button>
        </>
      }
    >
      <div>
        <label htmlFor="project-name" className="mb-1 block text-sm font-medium text-gray-700">
          Name
        </label>
        <input
          id="project-name"
          type="text"
          value={name}
          onChange={(e) => setName(e.target.value)}
          className="w-full rounded-control border border-gray-300 px-3 py-2 text-sm focus:border-primary-500 focus:outline-none focus:ring-primary-500"
          placeholder="e.g. Team Alpha"
          maxLength={255}
          data-autofocus
          disabled={isSubmitting}
        />
      </div>

      <div>
        <label
          htmlFor="project-description"
          className="mb-1 block text-sm font-medium text-gray-700"
        >
          Description <span className="text-gray-400">(optional)</span>
        </label>
        <textarea
          id="project-description"
          value={description}
          onChange={(e) => setDescription(e.target.value)}
          className="w-full rounded-control border border-gray-300 px-3 py-2 text-sm focus:border-primary-500 focus:outline-none focus:ring-primary-500"
          rows={3}
          maxLength={5000}
          disabled={isSubmitting}
        />
      </div>

      {error && (
        <div className="rounded-control border border-danger-200 bg-danger-50 px-3 py-2 text-sm text-danger-700">
          {error}
        </div>
      )}
    </Modal>
  );
};
