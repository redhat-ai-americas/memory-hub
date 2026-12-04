import type { SearchRequest, SearchResponse, SearchServiceHealth } from '@/types/search';
import { get, post } from './http';

/** Search playground (#714): the search_memory pipeline run with the person's grants. */
export const searchApi = {
  search: (body: SearchRequest) => post<SearchResponse>('/search', body),
  /** Whether embeddings and the reranker answer; cached by the BFF for 30 s. */
  searchHealth: () => get<SearchServiceHealth>('/search/health'),
};
