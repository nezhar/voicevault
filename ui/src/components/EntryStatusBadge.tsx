import React from 'react';
import { AlertCircle, CheckCircle, Clock } from 'lucide-react';

import { EntryStatus } from '../types';

const getStatusInfo = (status: EntryStatus) => {
  switch (status) {
    case 'NEW':
      return {
        label: 'Queued',
        color: 'text-blue-600 bg-blue-50 border-blue-200',
        icon: Clock,
      };
    case 'IN_PROGRESS':
      return {
        label: 'Processing',
        color: 'text-yellow-600 bg-yellow-50 border-yellow-200',
        icon: Clock,
      };
    case 'READY':
      return {
        label: 'Ready',
        color: 'text-green-600 bg-green-50 border-green-200',
        icon: CheckCircle,
      };
    case 'COMPLETE':
      return {
        label: 'Complete',
        color: 'text-green-600 bg-green-50 border-green-200',
        icon: CheckCircle,
      };
    case 'ERROR':
      return {
        label: 'Error',
        color: 'text-red-600 bg-red-50 border-red-200',
        icon: AlertCircle,
      };
    default:
      return {
        label: status,
        color: 'text-gray-600 bg-gray-50 border-gray-200',
        icon: Clock,
      };
  }
};

/** The entry's processing state as a small coloured pill. */
export const EntryStatusBadge: React.FC<{ status: EntryStatus }> = ({ status }) => {
  const info = getStatusInfo(status);
  const Icon = info.icon;
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium ${info.color}`}
    >
      <Icon className="mr-1 h-3 w-3" />
      {info.label}
    </span>
  );
};
