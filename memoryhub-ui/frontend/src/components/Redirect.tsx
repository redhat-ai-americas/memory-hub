import React, { useEffect } from 'react';
import { navigate } from '@/hooks/useHashRoute';

/** Replaces the current hash route, for screens that live elsewhere for this role. */
export const Redirect: React.FC<{ to: string; params?: Record<string, string> }> = ({ to, params }) => {
  useEffect(() => navigate(to, params, { replace: true }), [to, params]);
  return null;
};
