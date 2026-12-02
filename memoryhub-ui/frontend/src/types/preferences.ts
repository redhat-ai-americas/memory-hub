import type { Role } from './session';

/**
 * Preferences & privacy (#723), shaped like memoryhub-ui/backend/src/prefs_adapter.py
 * (#763): `GET/PATCH /api/me/prefs`, `GET /api/notifications`,
 * `POST /api/notifications/read`.
 */

export type BehaviorTemplate = 'balanced' | 'conservative' | 'proactive' | 'custom';
export type BehaviorChoice = 'confirmation' | 'cadence' | 'update';

/** The saved parts of the memory-behavior profile: what PATCH accepts. */
export interface BehaviorBody {
  template: BehaviorTemplate;
  include: string[];
  exclude: string[];
  custom_exclude: string[];
  confirmation: 'always' | 'sensitive' | 'never';
  cadence: 'every_turn' | 'session_end' | 'explicit';
  update: 'supersede' | 'branch' | 'ask';
}

/** The profile as the server returns it: the body plus its schema and revision. */
export interface BehaviorProfile extends BehaviorBody {
  schema: string;
  revision: number;
  updated_at: string | null;
}

export interface MyPrefs {
  write: { default_scope: 'user' | 'project' | 'campaign' | 'role'; default_weight: number };
  dreaming: { enabled: boolean; fade_after_days: number };
  /** One field for onboarding state (#711 reads and dismisses it). */
  onboarding: { dismissed: boolean };
  behavior: BehaviorProfile;
}

/** A partial change: PATCH /api/me/prefs refuses unknown keys, including the profile's schema and revision. */
export interface PrefsPatch {
  write?: Partial<MyPrefs['write']>;
  dreaming?: Partial<MyPrefs['dreaming']>;
  onboarding?: Partial<MyPrefs['onboarding']>;
  behavior?: Partial<BehaviorBody>;
}

export interface MyPrefsResponse {
  prefs: MyPrefs;
  /** Earlier revisions of the profile, newest first (at most five). */
  behavior_history: BehaviorProfile[];
  /** False while the person has saved nothing and the tenant defaults apply. */
  saved: boolean;
  profile: {
    schema: string;
    templates: Record<Exclude<BehaviorTemplate, 'custom'>, BehaviorBody>;
    categories: string[];
    excludes: string[];
    choices: Record<BehaviorChoice, string[]>;
    /** What MCP write_memory applies to the person's agents; the rest records intent. */
    enforced: string[];
  };
  account: {
    username: string;
    role: Role;
    agents: string[];
    projects: string[];
    roles: string[];
    own_memories: number;
  };
}

export interface NotificationItem {
  id: string;
  kind: 'review' | 'reads' | 'contradiction' | 'break_glass' | 'identity';
  severity: 'danger' | 'warning' | 'info';
  event_type: string;
  title: string;
  body: string;
  /** Hash path in the dashboard, for example `/review?tab=decided&id=…`. */
  href: string;
  at: string;
  unread: boolean;
}

export interface NotificationsResponse {
  items: NotificationItem[];
  unread: number;
  seen_at: string | null;
}

export interface NotificationsRead {
  seen_at: string | null;
  unread: number;
}

/** Owner-controlled grants; each invitation names one recipient and one private memory. */
export interface PromotionInvitation {
  id: string;
  memory_id: string;
  memory_stub: string;
  recipient: string;
  created_at: string;
}

export interface PromotionSharing {
  enabled: boolean;
  invitations: PromotionInvitation[];
}

export interface OnboardingStep {
  id: string;
  title: string;
  body: string;
  href: string;
  done: boolean;
}

export interface Onboarding {
  steps: OnboardingStep[];
  done: number;
  total: number;
  dismissed: boolean;
}
