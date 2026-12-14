import { contradictionsApi } from './contradictions';
import { curationApi } from './curation';
import { entitiesApi } from './entities';
import { graphApi } from './graph';
import { identitiesApi } from './identities';
import { memoriesApi } from './memories';
import { overviewApi } from './overview';
import { projectsApi } from './projects';
import { searchApi } from './search';
import { sessionApi } from './session';

export { ApiError, AUTH_REDIRECT_ATTEMPT_KEY, AUTH_REQUIRED_EVENT, AUTHORIZATION_CHANGED_EVENT } from './http';

/**
 * Every call the dashboard makes, one file per domain. Each one maps to a route
 * of the dashboard BFF (memoryhub-ui/backend); nothing here calls an endpoint
 * the BFF does not serve.
 *
 * A new domain gets its own file (for example `api/requests.ts` exporting
 * `requestsApi`) that pages import directly; this object is not extended.
 */
export const api = {
  ...sessionApi,
  ...overviewApi,
  ...memoriesApi,
  ...graphApi,
  ...searchApi,
  ...entitiesApi,
  ...identitiesApi,
  ...curationApi,
  ...contradictionsApi,
  /** Project names for filters on other pages; Projects & teams use `projectsApi` directly. */
  projects: (mine = false) => projectsApi.list(mine),
};
