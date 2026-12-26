import { useContext } from 'react';

import { ToastContext } from '../components/ui/toastContext';
import type { ToastApi } from '../components/ui/toastContext';

export function useToast(): ToastApi {
  const toast = useContext(ToastContext);
  if (!toast) {
    throw new Error('useToast must be used inside a ToastProvider');
  }
  return toast;
}
