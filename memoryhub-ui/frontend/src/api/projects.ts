import type { ProjectDetail, ProjectsResponse } from '@/types';
import { del, enc, get, post, qs } from './http';

/** Projects. */
export const projectsApi = {
  projects: (mine = false) => get<ProjectsResponse>(`/projects${qs({ mine: mine || undefined })}`),
  project: (name: string) => get<ProjectDetail>(`/projects/${enc(name)}`),
  createProject: (body: { name: string; description?: string; invite_only: boolean; members?: { user_id: string; role: 'member' | 'admin' }[] }) =>
    post<{ name: string }>('/projects', body),
  addMember: (name: string, body: { user_id: string; role: 'member' | 'admin' }) =>
    post<{ ok: boolean }>(`/projects/${enc(name)}/members`, body),
  removeMember: (name: string, userId: string) => del<void>(`/projects/${enc(name)}/members/${enc(userId)}`),
};
