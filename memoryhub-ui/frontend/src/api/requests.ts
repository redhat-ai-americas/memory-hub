import type {
  MyRequest,
  MyRequestsResponse,
  ReceivedPromotionInvitation,
  NewRequestPayload,
  RequestState,
} from '@/types/requests';
import { enc, get, post, qs } from './http';

/**
 * Requests: what a person asks for (My requests, #719). The review queue
 * adds its calls here, so both pages share one client.
 */
export const requestsApi = {
  /** The viewer's requests (users only); `counts` covers every state. */
  myRequests: (state?: RequestState) => get<MyRequestsResponse>(`/me/requests${qs({ state })}`),
  myRequest: (id: string) => get<MyRequest>(`/me/requests/${enc(id)}`),
  submitRequest: (body: NewRequestPayload) => post<MyRequest>('/me/requests', body),
  withdrawRequest: (id: string) => post<MyRequest>(`/me/requests/${enc(id)}/withdraw`),
  receivedPromotionInvitations: () =>
    get<{ items: ReceivedPromotionInvitation[] }>('/me/promotion-invitations/received'),
};
