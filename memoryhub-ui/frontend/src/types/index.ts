/**
 * API types for the MemoryHub dashboard BFF, one file per domain. Every figure
 * on screen comes from these responses; nothing is hard-coded in the UI.
 *
 * Import from '@/types' or from the domain file. A new domain gets its own
 * file and one line below.
 */
export type * from './session';
export type * from './accounts';
export type * from './overview';
export type * from './audit';
export type * from './memories';
export type * from './graph';
export type * from './entities';
export type * from './search';
export type * from './projects';
export type * from './contradictions';
export type * from './identities';
export type * from './curation';
export type * from './preferences';
export type * from './dreaming';
export type * from './requests';
export type * from './settings';
export type * from './knowledge';
export type * from './operations';
export type * from './incident';
export type * from './oauthPolicy';
