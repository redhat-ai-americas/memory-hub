import type {
  MyRequest,
  MyRequestsResponse,
  NewRequestPayload,
  RequestState,
  ReviewDecisionResult,
  ReviewQueueParams,
  ReviewQueueResponse,
  ReviewRequestDetail,
  ReviewRequestItem,
} from '@/types/requests';
import { enc, get, post, qs } from './http';

/**
 * Requests: what a person asks for (My requests, #719) and, in the review
 * queue (#730), what a reviewer decides. One client for both pages.
 */
export const requestsApi = {
  /** The viewer's requests (users only); `counts` covers every state. */
  myRequests: (state?: RequestState) => get<MyRequestsResponse>(`/me/requests${qs({ state })}`),
  myRequest: (id: string) => get<MyRequest>(`/me/requests/${enc(id)}`),
  submitRequest: (body: NewRequestPayload) => post<MyRequest>('/me/requests', body),
  withdrawRequest: (id: string) => post<MyRequest>(`/me/requests/${enc(id)}/withdraw`),

  /** Requests the viewer may decide (review_adapter.py, #749), with counts and open contradiction reports. */
  reviewQueue: (params: ReviewQueueParams = {}) => get<ReviewQueueResponse>(`/review${qs(params as Record<string, unknown>)}`),
  /** Opens one request for review; the server records the read. */
  reviewRequest: (id: string) => get<ReviewRequestDetail>(`/review/${enc(id)}`),
  /** Take a request (take = true) or hand it back. */
  assignReview: (id: string, take: boolean) => post<ReviewRequestItem>(`/review/${enc(id)}/assign`, { take }),
  decideReview: (id: string, decision: 'approve' | 'reject', comment?: string) =>
    post<ReviewDecisionResult>(`/review/${enc(id)}/decision`, { decision, ...(comment ? { comment } : {}) }),
  /** A moderator asks for a memory to be removed for good; another moderator decides. */
  requestHardDelete: (memoryId: string, reason: string) =>
    post<{ id: string; kind: 'hard_delete'; state: 'open' }>(`/memory/${enc(memoryId)}/hard-delete-request`, { reason }),
};
