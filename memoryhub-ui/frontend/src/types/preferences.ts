import type { Role } from './session';

export interface BehaviorProfile {
  schema: string;
  revision: number;
  template: 'balanced' | 'conservative' | 'proactive' | 'custom';
  include: string[];
  exclude: string[];
  custom_exclude: string[];
  confirmation: 'always' | 'sensitive' | 'never';
  cadence: 'every_turn' | 'session_end' | 'explicit';
  update: 'supersede' | 'branch' | 'ask';
  updated_at: string | null;
}

export interface MyPrefs {
  write: { default_scope: string; default_weight: number };
  privacy: { allow_promotion_by_others: boolean; show_in_team_directory: boolean };
  dreaming_fade_days: number;
  onboarding_dismissed?: boolean;
  behavior: BehaviorProfile;
  behavior_history?: BehaviorProfile[];
}

export interface MyPrefsResponse {
  prefs: MyPrefs;
  profile: {
    schema: string;
    templates: Record<string, BehaviorProfile>;
    categories: string[];
    excludes: string[];
    choices: Record<'confirmation' | 'cadence' | 'update', string[]>;
    applied_by: string[];
  };
  account: {
    username: string;
    name: string;
    email: string | null;
    role: Role;
    source: string;
    agents: string[];
    projects: string[];
    roles: string[];
    own_memories: number;
  };
}

export interface NotificationItem {
  id: string;
  kind: 'break_glass' | 'contradiction' | 'reads' | 'dream' | 'review';
  severity: 'danger' | 'warning' | 'info';
  title: string;
  body: string;
  at: string | null;
  href: string;
  unread: boolean;
}

export interface NotificationsResponse {
  items: NotificationItem[];
  unread: number;
  seen_at: string | null;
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
