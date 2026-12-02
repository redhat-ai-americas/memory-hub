import type {
  ApiKey,
  ApiKeyCreated,
  ApiKeyRotatedResponse,
  ApiKeysResponse,
  ClientCreatedResponse,
  ClientResponse,
  CreateClientPayload,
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
import { enc, get, patch, post, put, qs } from './http';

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
  identities: (filters: { status?: IdentityStatus; type?: IdentityType } = {}) =>
    get<IdentitiesResponse>(`/identities${qs(filters)}`),
  identity: (clientId: string) => get<IdentityDetail>(`/identities/${enc(clientId)}`),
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
