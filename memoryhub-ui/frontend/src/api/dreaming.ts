import type { DreamInsight, DreamReport, DreamSettings, DreamsResponse } from '@/types';
import { enc, get, post, put } from './http';

export const dreamingApi = {
  dreams: () => get<DreamsResponse>('/dreams'),
  dreamNow: (trigger: 'manual' | 'scheduled' = 'manual') =>
    post<DreamReport>(`/dreams/run?trigger=${enc(trigger)}`),
  saveDreamSettings: (body: Partial<DreamSettings>) => put<DreamSettings>('/dreams/settings', body),
  decideInsight: (runId: string, insightId: string, decision: 'accept' | 'dismiss', content?: string) =>
    post<DreamInsight>(`/dreams/${enc(runId)}/insights/${enc(insightId)}`,
      { decision, ...(content !== undefined ? { content } : {}) }),
};
