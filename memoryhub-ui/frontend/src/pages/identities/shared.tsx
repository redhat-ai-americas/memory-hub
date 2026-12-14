import React from 'react';
import type { Role } from '@/types';
import type { IdentityStatus, IdentityType, IdentityView } from '@/types/identities';
import { fmtRelative } from '@/utils/format';

export const TYPE_LABEL: Record<IdentityType, string> = {
  user: 'User agent',
  service: 'Service',
};

export const STATUS_LABEL: Record<IdentityStatus, string> = {
  new: 'New',
  active: 'Active',
  stale: 'Stale',
  revoked: 'Revoked',
};

/**
 * Mirrors Access.can_see_identity_activity: a person sees their own agents'
 * use and activity; an Admin sees a service identity's, never a user agent's
 * (that is its owner's activity). The server nulls the fields either way.
 */
export const activityVisible = (role: Role | undefined, identity: Pick<IdentityView, 'identity_type'>): boolean =>
  role === 'user' || identity.identity_type === 'service';

export const PRIVATE_ACTIVITY =
  'Last use and activity of a user agent are its owner’s activity, so they are not shown to admins.';

export const StatusLabel: React.FC<{ identity: IdentityView; role: Role | undefined }> = ({ identity, role }) => {
  if (identity.status) return <span className={`lbl id-st id-${identity.status}`}>{STATUS_LABEL[identity.status]}</span>;
  return (
    <span className="sm muted" title={activityVisible(role, identity) ? undefined : PRIVATE_ACTIVITY}>
      Not visible
    </span>
  );
};

export const lastUsedText = (identity: IdentityView, role: Role | undefined): string => {
  if (identity.last_used_at) return fmtRelative(identity.last_used_at);
  if (!activityVisible(role, identity)) return 'Not visible';
  return 'Never';
};

export const ownerText = (identity: IdentityView): string =>
  identity.owned ? 'You' : identity.bound ? 'Bound to a person' : 'No owner';

/** 24 one-hour bars of audit events, oldest first, ending with the current hour. */
export const Spark: React.FC<{ hourly: { hour: string; count: number }[]; now?: Date }> = ({ hourly, now = new Date() }) => {
  const HOUR = 3_600_000;
  const current = Math.floor(now.getTime() / HOUR);
  const byHour = new Map(hourly.map((h) => [Math.floor(new Date(h.hour).getTime() / HOUR), h.count]));
  const counts = Array.from({ length: 24 }, (_, i) => byHour.get(current - 23 + i) ?? 0);
  const max = Math.max(1, ...counts);
  return (
    <svg viewBox="0 0 240 36" className="id-spark" role="img" aria-label={`Events per hour, last 24 hours: ${counts.reduce((a, b) => a + b, 0)} in total`}>
      {counts.map((c, i) => (
        <rect key={i} x={i * 10} y={36 - (c / max) * 34 || 35} width="7" height={(c / max) * 34 || 1} rx="1.5" fill={c ? '#0066cc' : '#e0e0e0'} />
      ))}
    </svg>
  );
};
