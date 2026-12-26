import { describe, expect, it, beforeEach, vi } from 'vitest';
import { act, renderHook, waitFor } from '@testing-library/react';
import { RouteGuard, parsePath, pathForRoute, useRoute } from './useRoute';

const UUID = '8f3c1d2e-4b5a-4c6d-9e8f-0a1b2c3d4e5f';

describe('parsePath', () => {
  it('maps the root to the all-entries view', () => {
    expect(parsePath('/')).toEqual({ kind: 'all' });
  });

  it('maps /tokens to the PAT management view', () => {
    expect(parsePath('/tokens')).toEqual({ kind: 'tokens' });
  });

  it('maps /mine to the personal view', () => {
    expect(parsePath('/mine')).toEqual({ kind: 'mine' });
  });

  it('maps a project permalink to the project view', () => {
    expect(parsePath(`/projects/${UUID}`)).toEqual({ kind: 'project', projectId: UUID });
  });

  it('tolerates a trailing slash', () => {
    expect(parsePath(`/projects/${UUID}/`)).toEqual({ kind: 'project', projectId: UUID });
  });

  it('falls back to the root for a non-uuid project id', () => {
    expect(parsePath('/projects/not-a-uuid')).toEqual({ kind: 'all' });
  });

  it('falls back to the root for an unknown path', () => {
    expect(parsePath('/whatever')).toEqual({ kind: 'all' });
  });

  it('parses the admin path', () => {
    expect(parsePath('/admin')).toEqual({ kind: 'admin' });
  });

  it('does not treat admin sub-paths as the admin route', () => {
    expect(parsePath('/admin/secret')).toEqual({ kind: 'all' });
  });

  it('maps an entry link to the entry page', () => {
    expect(parsePath(`/entries/${UUID}`)).toEqual({ kind: 'entry', entryId: UUID });
    expect(parsePath(`/entries/${UUID}/`)).toEqual({ kind: 'entry', entryId: UUID });
    expect(parsePath('/entries/not-a-uuid')).toEqual({ kind: 'all' });
    expect(parsePath(`/entries/${UUID}/chat`)).toEqual({ kind: 'all' });
  });

  it('maps /upload to the public upload page', () => {
    expect(parsePath('/upload')).toEqual({ kind: 'upload' });
    expect(parsePath('/upload/extra')).toEqual({ kind: 'all' });
  });
});

describe('pathForRoute', () => {
  it('round-trips every route kind', () => {
    expect(pathForRoute({ kind: 'all' })).toBe('/');
    expect(pathForRoute({ kind: 'mine' })).toBe('/mine');
    expect(pathForRoute({ kind: 'tokens' })).toBe('/tokens');
    expect(pathForRoute({ kind: 'upload' })).toBe('/upload');
    expect(pathForRoute({ kind: 'project', projectId: UUID })).toBe(`/projects/${UUID}`);
    expect(pathForRoute({ kind: 'admin' })).toBe('/admin');
    // Where a card sent the user is not part of the address.
    expect(pathForRoute({ kind: 'entry', entryId: UUID, panel: 'chat' })).toBe(`/entries/${UUID}`);
  });
});

describe('useRoute', () => {
  beforeEach(() => {
    window.history.replaceState({}, '', '/');
  });

  it('starts from the current location', () => {
    window.history.replaceState({}, '', `/projects/${UUID}`);
    const { result } = renderHook(() => useRoute());
    expect(result.current.route).toEqual({ kind: 'project', projectId: UUID });
  });

  it('navigate pushes the new path and updates the route', () => {
    const { result } = renderHook(() => useRoute());
    act(() => result.current.navigate({ kind: 'project', projectId: UUID }));
    expect(window.location.pathname).toBe(`/projects/${UUID}`);
    expect(result.current.route).toEqual({ kind: 'project', projectId: UUID });
  });

  it('reacts to browser back', () => {
    const { result } = renderHook(() => useRoute());
    act(() => result.current.navigate({ kind: 'mine' }));
    act(() => {
      window.history.replaceState({}, '', '/');
      window.dispatchEvent(new PopStateEvent('popstate'));
    });
    expect(result.current.route).toEqual({ kind: 'all' });
  });

  describe('with a guard on the page', () => {
    const ENTRY = `/entries/${UUID}`;

    const onEntryPage = (answer: () => Promise<boolean>) => {
      const leave = vi.fn(answer);
      const guard: { current: RouteGuard | null } = { current: null };
      const hook = renderHook(() => useRoute(guard));
      act(() => hook.result.current.navigate({ kind: 'entry', entryId: UUID }));
      guard.current = leave;
      return { ...hook, guard, leave };
    };

    it('stays on the page when Back is refused', async () => {
      const { result, leave } = onEntryPage(async () => false);

      act(() => window.history.back());
      await waitFor(() => expect(leave).toHaveBeenCalledTimes(1));
      await waitFor(() => expect(window.location.pathname).toBe(ENTRY));
      expect(result.current.route).toEqual({ kind: 'entry', entryId: UUID });
    });

    it('asks while on the page, then goes on when allowed', async () => {
      let pathWhileAsking = '';
      const { result, leave } = onEntryPage(async () => {
        pathWhileAsking = window.location.pathname;
        return true;
      });

      act(() => window.history.back());
      await waitFor(() => expect(result.current.route).toEqual({ kind: 'all' }));
      expect(window.location.pathname).toBe('/');
      expect(pathWhileAsking).toBe(ENTRY);
      expect(leave).toHaveBeenCalledTimes(1);

      // Forward again reaches the page, as the history was kept.
      act(() => window.history.forward());
      await waitFor(() => expect(result.current.route).toEqual({ kind: 'entry', entryId: UUID }));
    });

    it('lets Back through when nothing is guarded', async () => {
      const { result, guard, leave } = onEntryPage(async () => false);
      guard.current = null;

      act(() => window.history.back());
      await waitFor(() => expect(result.current.route).toEqual({ kind: 'all' }));
      expect(leave).not.toHaveBeenCalled();
    });
  });
});
