import type { ApiKeyRotatedResponse, ClientCreatedResponse, ClientResponse, CreateClientPayload, SecretRotatedResponse, UpdateClientPayload, UserRow } from '@/types';
import { enc, get, patch, post } from './http';

/** Identities & OAuth clients. */
export const identitiesApi = {
  users: () => get<UserRow[]>('/users'),
  clients: () => get<ClientResponse[]>('/clients'),
  createClient: (payload: CreateClientPayload) => post<ClientCreatedResponse>('/clients', payload),
  updateClient: (clientId: string, payload: UpdateClientPayload) =>
    patch<ClientResponse>(`/clients/${enc(clientId)}`, payload),
  rotateSecret: (clientId: string) => post<SecretRotatedResponse>(`/clients/${enc(clientId)}/rotate-secret`),
  rotateApiKey: (clientId: string) => post<ApiKeyRotatedResponse>(`/clients/${enc(clientId)}/rotate-api-key`),
};
