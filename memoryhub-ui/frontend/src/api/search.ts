import type { SearchRequest, SearchResponse } from '@/types';
import { post } from './http';

/** Search playground. */
export const searchApi = {
  /** Search playground: the same Core retrieval agents use, limited to what the person may read. */
  search: (body: SearchRequest) => post<SearchResponse>('/search', body),
};
