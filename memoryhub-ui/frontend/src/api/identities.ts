import type {
  ApiKey,
  ApiKeyCreated,
  ApiKeyRotatedResponse,
  ApiKeysResponse,
  ClientCreatedResponse,
  ClientResponse,
  CreateClientPayload,
  IdentityDirectoryPerson,
  IdentitiesResponse,
  IdentityDetail,
  IdentityStatus,
  IdentityType,
  IdentityView,
  NewApiKey,
  SecretRotatedResponse,
  ServiceKeysPage,
  UpdateClientPayload,
  UserRow,
} from '@/types/identities';
import { del, enc, get, patch, post, put, qs } from './http';

/** Identities, OAuth clients and named API keys (routes.py, identities_adapter.py). */
export const identitiesApi = {
  users: () => get<UserRow[]>('/users'),
  clients: () => get<ClientResponse[]>('/clients'),
  createClient: (payload: CreateClientPayload) => post<ClientCreatedResponse>('/clients', payload),
  updateClient: (clientId: string, payload: UpdateClientPayload) =>
    patch<ClientResponse>(`/clients/${enc(clientId)}`, payload),
  rotateSecret: (clientId: string) => post<SecretRotatedResponse>(`/clients/${enc(clientId)}/rotate-secret`),
  rotateApiKey: (clientId: string) => post<ApiKeyRotatedResponse>(`/clients/${enc(clientId)}/rotate-api-key`),

  /** Agents and identities with status and last use where the viewer may see them. */
  identities: <TIdentity = IdentityView>(filters: { status?: IdentityStatus; type?: IdentityType } = {}) =>
    get<IdentitiesResponse<TIdentity>>(`/identities${qs(filters)}`),
  /** Account directory is owned by the Users & access capability. */
  people: () => get<{ items: IdentityDirectoryPerson[] }>('/accounts/identity-directory'),
  identity: (clientId: string) => get<IdentityDetail>(`/identities/${enc(clientId)}`),
  roleScopes: (subjects: string[] = []) => {
    const query = new URLSearchParams();
    subjects.forEach((subject) => query.append('subject', subject));
    return get<{ items: string[]; roles?: { name: string; members: number; memories: number }[];
      subject_roles?: Record<string, string[]> }>(`/roles${query.size ? `?${query}` : ''}`);
  },
  assignRole: (kind: 'person' | 'client', subjectId: string, role: string) =>
    kind === 'person'
      ? put<{ changed: boolean; items: string[] }>(`/people/${enc(subjectId)}/roles/${enc(role)}`, {})
      : put<{ changed: boolean; items: string[] }>(`/identities/${enc(subjectId)}/roles/${enc(role)}`, {}),
  revokeRole: (kind: 'person' | 'client', subjectId: string, role: string) =>
    kind === 'person'
      ? del<{ changed: boolean; items: string[] }>(`/people/${enc(subjectId)}/roles/${enc(role)}`)
      : del<{ changed: boolean; items: string[] }>(`/identities/${enc(subjectId)}/roles/${enc(role)}`),
  identityRoles: (clientId: string) => get<{ items: string[] }>(`/identities/${enc(clientId)}/roles`),
  assignIdentityRole: (clientId: string, role: string) =>
    put<{ changed: boolean; items: string[] }>(`/identities/${enc(clientId)}/roles/${enc(role)}`, {}),
  revokeIdentityRole: (clientId: string, role: string) =>
    del<{ changed: boolean; items: string[] }>(`/identities/${enc(clientId)}/roles/${enc(role)}`),
  /** Admin only: assign, change or clear (null) the person an agent belongs to. */
  setIdentityOwner: (clientId: string, owner: string | null) =>
    put<IdentityView>(`/identities/${enc(clientId)}/owner`, { owner }),
  /** User only: link an unowned agent by showing one of its API keys. */
  linkAgent: (apiKey: string) => post<IdentityView>('/identities/link', { api_key: apiKey }),
  apiKeys: (clientId: string) => get<ApiKeysResponse>(`/clients/${enc(clientId)}/keys`),
  serviceKeys: (offset = 0, limit = 50) => get<ServiceKeysPage>(`/clients/service-keys?offset=${offset}&limit=${limit}`),
  issueApiKey: (clientId: string, body: NewApiKey) => post<ApiKeyCreated>(`/clients/${enc(clientId)}/keys`, body),
  revokeApiKey: (clientId: string, keyId: string) => post<ApiKey>(`/clients/${enc(clientId)}/keys/${enc(keyId)}/revoke`),
};
