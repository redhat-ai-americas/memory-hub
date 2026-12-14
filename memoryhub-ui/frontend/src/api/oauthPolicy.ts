import { enc, get, post } from './http';
import type { ClientPolicy, TrustedIssuer } from '@/types/oauthPolicy';

export const oauthPolicyApi = {
  policy: () => get<ClientPolicy>('/clients/policy'),
  issuers: () => get<{ items: TrustedIssuer[] }>('/clients/issuers'),
  addIssuer: (body: { issuer: string; audience: string; jwks: object }) => post<TrustedIssuer>('/clients/issuers', body),
  verifyIssuer: (id: string, proof_token: string) => post<TrustedIssuer>(`/clients/issuers/${enc(id)}/verify`, { proof_token }),
  disableIssuer: (id: string) => post<TrustedIssuer>(`/clients/issuers/${enc(id)}/disable`),
};
