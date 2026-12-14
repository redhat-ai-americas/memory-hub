import React, { useEffect, useState } from 'react';
import { api, AUTH_REDIRECT_ATTEMPT_KEY, AUTH_REQUIRED_EVENT } from '@/api/client';
import { AppProvider, Shell, useApp } from '@/components/Shell';
import { ErrorBoundary } from '@/components/ErrorBoundary';
import { Empty } from '@/components/ui';
import { ToastProvider } from '@/components/ui';
import { navigate, useHashRoute, type HashRoute } from '@/hooks/useHashRoute';
import { menuFor, movedFor } from '@/nav';
import InviteAccept from '@/pages/InviteAccept';
import { anyScreen, findScreen, type ScreenDef } from '@/routes';

// Old bookmarks from the previous dashboard keep working.
const LEGACY: Record<string, { path: string; params?: Record<string, string> }> = {
  '/status': { path: '/overview' },
  '/contradictions': { path: '/review' },
  '/curation-rules': { path: '/curation' },
  '/rules': { path: '/curation' },
  '/users': { path: '/identities' },
  '/graph': { path: '/memories', params: { view: 'graph' } },
};

const beginSignIn = () => {
  try {
    if (window.sessionStorage.getItem(AUTH_REDIRECT_ATTEMPT_KEY) === '1') return false;
    window.sessionStorage.setItem(AUTH_REDIRECT_ATTEMPT_KEY, '1');
  } catch {
    // Continue with the OpenShift redirect when storage is unavailable.
  }
  // Clear a stale oauth-proxy cookie before asking OpenShift to authenticate
  // again. A valid proxy cookie can still carry an access token the BFF no
  // longer accepts, in which case reloading `/` just repeats the same 401.
  window.location.replace('/oauth/sign_out?rd=%2F');
  return true;
};

/** A screen that exists, but not for this role (or not with Labs off). */
const Unavailable: React.FC<{ labs?: boolean }> = ({ labs }) => {
  const { role } = useApp();
  return (
    <div className="body">
      <div className="card">
        {labs ? (
          <Empty title="Part of MemoryHub Labs">This screen is an experimental feature that is turned off in this deployment.</Empty>
        ) : (
          <Empty title={role === 'admin' ? 'Not available to platform admins' : 'Only platform admins can open this'}>
            {role === 'admin'
              ? 'This screen works with personal memories, which stay private to their owner.'
              : 'Identities, OAuth clients and contradiction review are managed by platform admins.'}
          </Empty>
        )}
      </div>
    </div>
  );
};

/** Browser tab title: the menu label for a menu screen, the screen title for detail pages. */
const DocTitle: React.FC<{ screen: ScreenDef | undefined }> = ({ screen }) => {
  const title = screen?.label ?? screen?.title;
  useEffect(() => {
    if (title) document.title = `MemoryHub · ${title}`;
  }, [title]);
  return null;
};

/** The registered screen for this role at the current path (routes/<role>/*.tsx). */
const Screen: React.FC<{ route: HashRoute }> = ({ route }) => {
  const { me, role } = useApp();
  const labs = Boolean(me?.labs);
  const screen = findScreen(role, route.path);
  const moved = screen ? undefined : movedFor(role, route.path);
  const known = screen !== undefined || moved !== undefined || anyScreen(route.path);

  useEffect(() => {
    if (moved) {
      // A screen that now lives inside a hub: keep its parameters, add the view.
      const next = new URLSearchParams(route.params);
      next.set('view', moved.view);
      navigate(moved.path, next, { replace: true });
    } else if (!known) {
      navigate('/overview', undefined, { replace: true });
    }
  }, [moved, known, route.params]);

  const menu = menuFor(role, labs);
  const nav = screen ? (screen.nav ?? screen.path) : '';
  const activePath = menu.some((s) => s.items.some((i) => i.path === nav)) ? nav : '';
  const blockedByLabs = Boolean(screen?.labs && !labs);
  return (
    <Shell activePath={activePath} menu={menu}>
      {/* key resets page state when moving between screens */}
      <React.Fragment key={screen?.path ?? route.path}>
        <DocTitle screen={screen} />
        <ErrorBoundary key={route.path}>
          {screen && !blockedByLabs ? screen.render(route) : known && !moved ? <Unavailable labs={blockedByLabs} /> : null}
        </ErrorBoundary>
      </React.Fragment>
    </Shell>
  );
};

const Routed: React.FC = () => {
  const route = useHashRoute();
  const [authRequired, setAuthRequired] = useState(false);

  useEffect(() => {
    api
      .authStatus()
      .then((s) => { if (!s.authenticated) setAuthRequired(!beginSignIn()); })
      .catch(() => undefined);
    const onAuth = () => setAuthRequired(!beginSignIn());
    window.addEventListener(AUTH_REQUIRED_EVENT, onAuth);
    return () => window.removeEventListener(AUTH_REQUIRED_EVENT, onAuth);
  }, []);

  useEffect(() => {
    const legacy = LEGACY[route.path];
    if (legacy) navigate(legacy.path, legacy.params, { replace: true });
    else if (route.path === '/') navigate('/overview', undefined, { replace: true });
  }, [route.path]);

  if (route.path === '/invite') return <InviteAccept route={route} />;
  if (authRequired) {
    // The dashboard sits behind the OpenShift oauth-proxy: signing in again is a fresh page load.
    return (
      <div className="body">
        <div className="card">
          <Empty
            title="Your session has ended"
            action={
              <button type="button" className="btn bp" onClick={() => {
                try { window.sessionStorage.removeItem(AUTH_REDIRECT_ATTEMPT_KEY); } catch { /* storage unavailable */ }
                window.location.replace('/oauth/sign_out?rd=%2F');
              }}>
                Sign in again
              </button>
            }
          >
            Sign in through OpenShift to keep working with MemoryHub.
          </Empty>
        </div>
      </div>
    );
  }
  if (route.path === '/' || LEGACY[route.path]) return null;
  return (
    <AppProvider>
      <Screen route={route} />
    </AppProvider>
  );
};

const App: React.FC = () => (
  <ToastProvider>
    <Routed />
  </ToastProvider>
);

export default App;
