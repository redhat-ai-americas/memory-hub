import type { ConnectInfo, VerificationHistory, VerificationResult } from '@/types/connect';
import { get, post } from './http';

export const connectApi = {
  info: () => get<ConnectInfo>('/connect'),
  history: () => get<VerificationHistory>('/verify'),
  run: () => post<VerificationResult>('/verify/run'),
};
