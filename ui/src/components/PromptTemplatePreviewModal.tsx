import React from 'react';
import ReactMarkdown from 'react-markdown';

import { Modal } from './ui/Modal';

interface PromptTemplatePreviewModalProps {
  bodyMarkdown: string;
  isOpen: boolean;
  title: string;
  onClose: () => void;
}

export const PromptTemplatePreviewModal: React.FC<PromptTemplatePreviewModalProps> = ({
  bodyMarkdown,
  isOpen,
  title,
  onClose,
}) => {
  return (
    <Modal
      open={isOpen}
      onClose={onClose}
      title={title}
      description="Rendered markdown preview"
      size="2xl"
      closeLabel="Close preview"
    >
      <div className="prose prose-sm max-w-none">
        <ReactMarkdown>{bodyMarkdown}</ReactMarkdown>
      </div>
    </Modal>
  );
};
