import React, { useState } from 'react';
import { Tab } from '@headlessui/react';

import { PromptTemplate, PromptTemplateCreate, PromptTemplateUpdate, SystemPrompt } from '../types';
import { PromptTemplateManager } from './PromptTemplateManager';
import { SystemPromptSettings } from './SystemPromptSettings';
import { Modal } from './ui/Modal';

const TABS = ['templates', 'system-prompts'] as const;
type SettingsTab = (typeof TABS)[number];

interface SettingsModalProps {
  templates: PromptTemplate[];
  isOpen: boolean;
  isLoading: boolean;
  error: string | null;
  onClose: () => void;
  onCreate: (template: PromptTemplateCreate) => Promise<void> | void;
  onUpdate: (id: string, template: PromptTemplateUpdate) => Promise<void> | void;
  onDelete: (id: string) => Promise<void> | void;
  systemPrompts: SystemPrompt[];
  systemPromptsLoading: boolean;
  systemPromptsError: string | null;
  onUpdateSystemPrompt: (task: string, body: string) => Promise<void>;
  onResetSystemPrompt: (task: string) => Promise<void>;
}

export const SettingsModal: React.FC<SettingsModalProps> = ({
  templates,
  isOpen,
  isLoading,
  error,
  onClose,
  onCreate,
  onUpdate,
  onDelete,
  systemPrompts,
  systemPromptsLoading,
  systemPromptsError,
  onUpdateSystemPrompt,
  onResetSystemPrompt,
}) => {
  const [activeTab, setActiveTab] = useState<SettingsTab>('templates');

  const tabClass = ({ selected }: { selected: boolean }) =>
    `-mb-px border-b-2 py-3 text-sm font-medium transition-colors focus:outline-none focus-visible:text-primary-700 ${
      selected
        ? 'border-primary-600 text-primary-600'
        : 'border-transparent text-gray-500 hover:text-gray-700'
    }`;

  return (
    <Modal
      open={isOpen}
      onClose={onClose}
      title="Settings"
      size="6xl"
      tall
      // Prompt drafts are long: only Escape or the close button leave.
      closeOnBackdrop={false}
      closeLabel="Close settings"
      bodyClassName="flex min-h-0 flex-1 flex-col"
    >
      {/* Both panels stay mounted, so switching tabs keeps unsaved drafts. */}
      <Tab.Group
        selectedIndex={TABS.indexOf(activeTab)}
        onChange={(index) => setActiveTab(TABS[index])}
      >
        <Tab.List className="flex gap-4 border-b border-gray-200 px-4 sm:px-6">
          <Tab className={tabClass}>Templates</Tab>
          <Tab className={tabClass}>System Prompts</Tab>
        </Tab.List>
        <Tab.Panels className="flex min-h-0 flex-1 flex-col">
          <Tab.Panel unmount={false} className="min-h-0 flex-1 overflow-auto focus:outline-none">
            <PromptTemplateManager
              templates={templates}
              isOpen={isOpen}
              isLoading={isLoading}
              error={error}
              onCreate={onCreate}
              onUpdate={onUpdate}
              onDelete={onDelete}
            />
          </Tab.Panel>
          <Tab.Panel unmount={false} className="min-h-0 flex-1 overflow-auto focus:outline-none">
            <SystemPromptSettings
              prompts={systemPrompts}
              isLoading={systemPromptsLoading}
              error={systemPromptsError}
              onUpdate={onUpdateSystemPrompt}
              onReset={onResetSystemPrompt}
            />
          </Tab.Panel>
        </Tab.Panels>
      </Tab.Group>
    </Modal>
  );
};
