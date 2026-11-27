import { afterEach, describe, expect, it, vi } from 'vitest';
import { ApiClient, ApiError } from '../../frontend/src/api';

afterEach(() => vi.unstubAllGlobals());

describe('modem reconnect', () => {
  it('sends an authenticated POST and returns the modem acceptance', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ status: 'accepted' }), { status: 202 }),
    );
    vi.stubGlobal('fetch', fetchMock);
    await expect(new ApiClient('local-token').reconnect()).resolves.toEqual({
      status: 'accepted',
    });
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/v1/reconnect',
      expect.objectContaining({
        method: 'POST',
        headers: expect.objectContaining({ Authorization: 'Bearer local-token' }),
      }),
    );
  });

  it('propagates rejected reconnect requests as errors', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(null, { status: 501 })));
    await expect(new ApiClient('local-token').reconnect()).rejects.toMatchObject({
      name: 'ApiError', status: 501,
    } satisfies Partial<ApiError>);
  });

  it('rejects an unexpected success response instead of claiming acceptance', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ status: 'unknown' }), { status: 202 }),
    ));
    await expect(new ApiClient('local-token').reconnect()).rejects.toThrow(
      'Unexpected reconnect response.',
    );
  });
});
