/** HTTP plumbing shared by every domain client in this folder. */

export const BASE = '/api';

export class ApiError extends Error {
  status: number;
  detail: string;
  constructor(status: number, detail: string) {
    super(detail || `Request failed (${status})`);
    this.status = status;
    this.detail = detail;
  }
}

/** Fired when the BFF says the dev API-key session is missing or expired. */
export const AUTH_REQUIRED_EVENT = 'memoryhub:auth-required';
export const AUTHORIZATION_CHANGED_EVENT = 'memoryhub:authorization-changed';
export const AUTH_REDIRECT_ATTEMPT_KEY = 'memoryhub.auth-redirect-attempted';

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${BASE}${path}`, {
      method,
      credentials: 'same-origin',
      // QA 2026-11-10: GETs are the dashboard loading a page. The marker only
      // categorises a denied call in the audit log (dashboard check vs user
      // action); it never grants or hides anything.
      headers: {
        ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}),
        ...(method === 'GET' ? { 'X-MemoryHub-Request': 'background' } : {}),
      },
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new ApiError(0, 'The dashboard backend is not reachable.');
  }
  if (!response.ok) {
    let detail = '';
    try {
      const data = await response.json();
      detail = typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail ?? data);
    } catch {
      detail = await response.text().catch(() => '');
    }
    if (response.status === 401 && !path.startsWith('/auth/')) {
      window.dispatchEvent(new Event(AUTH_REQUIRED_EVENT));
    }
    throw new ApiError(response.status, detail || response.statusText);
  }
  if (response.status === 204) return undefined as T;
  const contentType = response.headers.get('content-type') ?? '';
  if (!contentType.toLowerCase().includes('application/json') && !contentType.toLowerCase().includes('+json')) {
    // oauth-proxy can redirect a protected API request to its HTML sign-in
    // page. fetch follows that redirect, which otherwise looks like a JSON
    // parse failure and leaves the dashboard stuck on its retry screen.
    if (response.redirected && !path.startsWith('/auth/')) {
      window.dispatchEvent(new Event(AUTH_REQUIRED_EVENT));
      throw new ApiError(401, 'OpenShift sign-in is required.');
    }
    throw new ApiError(response.status, 'The dashboard backend returned an unexpected response.');
  }
  return (await response.json()) as T;
}

export const get = <T,>(path: string) => request<T>('GET', path);
export const post = <T,>(path: string, body: unknown = {}) => request<T>('POST', path, body);
export const patch = <T,>(path: string, body: unknown) => request<T>('PATCH', path, body);
export const put = <T,>(path: string, body: unknown) => request<T>('PUT', path, body);
export const del = <T,>(path: string) => request<T>('DELETE', path);

export const qs = (params: Record<string, unknown>): string => {
  const search = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => {
    if (value === undefined || value === null || value === '') return;
    if (Array.isArray(value)) value.forEach((v) => search.append(key, String(v)));
    else search.set(key, String(value));
  });
  const text = search.toString();
  return text ? `?${text}` : '';
};
export const enc = encodeURIComponent;
