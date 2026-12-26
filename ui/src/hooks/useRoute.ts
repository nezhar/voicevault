import { MutableRefObject, useCallback, useEffect, useRef, useState } from 'react';

// The tabs of the entry page; 'transcript' is a tab of its own only on narrow screens.
export type EntryPanel = 'transcript' | 'chat' | 'summary' | 'details' | 'history';

export type Route =
  | { kind: 'all' }
  | { kind: 'mine' }
  | { kind: 'tokens' }
  | { kind: 'admin' }
  | { kind: 'upload' }
  | { kind: 'oauth-consent' }
  | { kind: 'project'; projectId: string }
  // panel and editTranscript are where a card sent the user; the URL holds only the id.
  | { kind: 'entry'; entryId: string; panel?: EntryPanel; editTranscript?: boolean };

/** The routes that show a list of entries. */
export type ListRoute = Extract<Route, { kind: 'all' } | { kind: 'mine' } | { kind: 'project' }>;

export const isListRoute = (route: Route): route is ListRoute =>
  route.kind === 'all' || route.kind === 'mine' || route.kind === 'project';

const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const PROJECT_PATH = /^\/projects\/([^/]+)\/?$/;
const ENTRY_PATH = /^\/entries\/([^/]+)\/?$/;

export const parsePath = (pathname: string): Route => {
  if (pathname === '/tokens') {
    return { kind: 'tokens' };
  }

  if (pathname === '/mine') {
    return { kind: 'mine' };
  }

  if (pathname === '/admin') {
    return { kind: 'admin' };
  }

  // Public page for single-use upload links; the link itself sits in the fragment.
  if (pathname === '/upload') {
    return { kind: 'upload' };
  }

  // An MCP client's OAuth sign-in waits here; its request id is the fragment.
  if (pathname === '/oauth/consent') {
    return { kind: 'oauth-consent' };
  }

  const match = PROJECT_PATH.exec(pathname);
  if (match && UUID_PATTERN.test(match[1])) {
    return { kind: 'project', projectId: match[1] };
  }

  const entry = ENTRY_PATH.exec(pathname);
  if (entry && UUID_PATTERN.test(entry[1])) {
    return { kind: 'entry', entryId: entry[1] };
  }

  // Anything unrecognised — including a malformed project id — goes home
  // rather than firing an API call that is guaranteed to 404.
  return { kind: 'all' };
};

export const pathForRoute = (route: Route): string => {
  switch (route.kind) {
    case 'mine':
      return '/mine';
    case 'tokens':
      return '/tokens';
    case 'project':
      return `/projects/${route.projectId}`;
    case 'entry':
      return `/entries/${route.entryId}`;
    case 'admin':
      return '/admin';
    case 'upload':
      return '/upload';
    case 'oauth-consent':
      return '/oauth/consent';
    default:
      return '/';
  }
};

export const permalinkFor = (projectId: string): string =>
  `${window.location.origin}${pathForRoute({ kind: 'project', projectId })}`;

// Resolves to whether the page may be left; set while leaving would lose work.
export type RouteGuard = () => Promise<boolean>;

// Where a history entry sits in this tab's session history, so Back and Forward
// can be undone while a guard decides.
const positionOf = (state: unknown): number | null => {
  const position = (state as { vvPosition?: unknown } | null)?.vvPosition;
  return typeof position === 'number' ? position : null;
};

export const useRoute = (guard?: MutableRefObject<RouteGuard | null>) => {
  const [route, setRoute] = useState<Route>(() => parsePath(window.location.pathname));
  const position = useRef(0);

  useEffect(() => {
    const known = positionOf(window.history.state);
    if (known === null) {
      window.history.replaceState({ ...(window.history.state ?? {}), vvPosition: 0 }, '');
    }
    position.current = known ?? 0;

    // Resolves when a history.go of our own has landed.
    let landed: (() => void) | null = null;
    let asking = false;
    const travel = (delta: number) =>
      new Promise<void>((resolve) => {
        if (delta === 0) return resolve();
        landed = resolve;
        window.history.go(delta);
      });

    const handlePopState = (event: PopStateEvent) => {
      const from = position.current;
      const to = positionOf(event.state);
      if (to !== null) position.current = to;
      if (landed) {
        const done = landed;
        landed = null;
        done();
        return;
      }
      const leave = guard?.current;
      // An entry without a position (a fragment link) cannot be undone: let it through.
      if (to === null || (!leave && !asking)) {
        setRoute(parsePath(window.location.pathname));
        return;
      }
      // Back or Forward again while the guard is still asking: stay put.
      if (asking || !leave) {
        void travel(from - to);
        return;
      }
      asking = true;
      void (async () => {
        try {
          // Back on the page while it settles; only then on to where the user went.
          await travel(from - to);
          if (await leave()) {
            await travel(to - from);
            setRoute(parsePath(window.location.pathname));
          }
        } finally {
          asking = false;
        }
      })();
    };
    window.addEventListener('popstate', handlePopState);
    return () => window.removeEventListener('popstate', handlePopState);
  }, [guard]);

  const navigate = useCallback((next: Route) => {
    const path = pathForRoute(next);
    if (path !== window.location.pathname) {
      position.current += 1;
      window.history.pushState({ vvPosition: position.current }, '', path);
    }
    setRoute(next);
  }, []);

  return { route, navigate };
};
