import { afterEach, describe, expect, it, vi } from 'vitest';

import { entryApi } from './api';

const encoder = new TextEncoder();

// A text/event-stream body delivered in the given pieces, split anywhere.
const streamOf = (...pieces: string[]) =>
  new Response(
    new ReadableStream({
      start(controller) {
        for (const piece of pieces) controller.enqueue(encoder.encode(piece));
        controller.close();
      },
    }),
    { status: 200, headers: { 'Content-Type': 'text/event-stream; charset=utf-8' } },
  );

const event = (data: object) => `data: ${JSON.stringify(data)}\n\n`;

const stubFetch = (response: Response) => {
  const fetchMock = vi.fn().mockResolvedValue(response);
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
};

afterEach(() => {
  vi.unstubAllGlobals();
  localStorage.clear();
});

describe('entryApi.chatWithEntry', () => {
  it('asks for an event stream and reports progress until the answer', async () => {
    const answer = event({ type: 'answer', message: 'Ana did.', timestamp: '2026-12-25T10:00:00' });
    const fetchMock = stubFetch(
      streamOf(
        event({ type: 'progress', stage: 'map', done: 0, total: 2 }).slice(0, 9),
        event({ type: 'progress', stage: 'map', done: 0, total: 2 }).slice(9),
        ': keep-alive\n\n',
        event({ type: 'progress', stage: 'map', done: 2, total: 2 }),
        event({ type: 'progress', stage: 'reduce' }) + answer.slice(0, 20),
        answer.slice(20),
      ),
    );
    localStorage.setItem('auth_token', 'secret');
    const progress = vi.fn();

    const response = await entryApi.chatWithEntry('entry-1', { message: 'Who?' }, progress);

    expect(response).toEqual({ message: 'Ana did.', timestamp: '2026-12-25T10:00:00' });
    expect(progress.mock.calls.map(([update]) => update)).toEqual([
      { type: 'progress', stage: 'map', done: 0, total: 2 },
      { type: 'progress', stage: 'map', done: 2, total: 2 },
      { type: 'progress', stage: 'reduce' },
    ]);
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe('/api/entries/entry-1/chat');
    expect(init.method).toBe('POST');
    expect(init.credentials).toBe('include');
    expect(init.headers).toMatchObject({
      Accept: 'text/event-stream',
      Authorization: 'Bearer secret',
      'Content-Type': 'application/json',
    });
    expect(JSON.parse(init.body)).toEqual({ message: 'Who?' });
  });

  it('rejects with the error event', async () => {
    stubFetch(streamOf(event({ type: 'error', detail: 'Failed to generate chat response' })));
    await expect(entryApi.chatWithEntry('entry-1', { message: 'Who?' })).rejects.toThrow(
      'Failed to generate chat response',
    );
  });

  it('rejects a stream that ends without an answer', async () => {
    stubFetch(streamOf(event({ type: 'progress', stage: 'reduce' })));
    await expect(entryApi.chatWithEntry('entry-1', { message: 'Who?' })).rejects.toThrow(
      'without an answer',
    );
  });

  it('accepts a plain JSON reply', async () => {
    stubFetch(
      new Response(JSON.stringify({ message: 'Hi', timestamp: '2026-12-25T10:00:00' }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    );
    await expect(entryApi.chatWithEntry('entry-1', { message: 'Who?' })).resolves.toEqual({
      message: 'Hi',
      timestamp: '2026-12-25T10:00:00',
    });
  });

  it('passes on refusals and signs out on 401', async () => {
    stubFetch(
      new Response(JSON.stringify({ detail: 'Entry is not ready for chat.' }), { status: 400 }),
    );
    await expect(entryApi.chatWithEntry('entry-1', { message: 'Who?' })).rejects.toThrow(
      'Entry is not ready for chat.',
    );

    localStorage.setItem('auth_token', 'expired');
    const signedOut = vi.fn();
    window.addEventListener('voicevault:unauthorized', signedOut);
    stubFetch(new Response('{}', { status: 401 }));
    await expect(entryApi.chatWithEntry('entry-1', { message: 'Who?' })).rejects.toThrow(
      'HTTP 401',
    );
    window.removeEventListener('voicevault:unauthorized', signedOut);
    expect(signedOut).toHaveBeenCalledTimes(1);
    expect(localStorage.getItem('auth_token')).toBeNull();
  });
});
