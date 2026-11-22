import type { IssuedSession, SessionApi } from '../auth/session.js';
import type { IdeaCapture } from '../capture/types.js';

const apiError = 'Could not connect to FOGG. Try again.';

function readSession(data: unknown): IssuedSession {
  if (typeof data !== 'object' || data === null) throw new Error(apiError);
  const { account_id, access_token, refresh_token, expires_at } = data as Record<string, unknown>;
  const expiresAt = typeof expires_at === 'string' ? Date.parse(expires_at) : NaN;
  if (
    typeof account_id !== 'string' || !account_id ||
    typeof access_token !== 'string' || !access_token ||
    typeof refresh_token !== 'string' || !refresh_token ||
    !Number.isFinite(expiresAt) || expiresAt <= Date.now()
  ) {
    throw new Error(apiError);
  }
  return { accountId: account_id, accessToken: access_token, refreshToken: refresh_token, expiresAt };
}

export function createSessionApi(apiOrigin: string, clientId: string): SessionApi {
  async function post(path: string, body: Record<string, string>): Promise<Response> {
    try {
      return await fetch(new URL(path, apiOrigin), {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ client_id: clientId, ...body }),
        cache: 'no-store',
        credentials: 'omit',
        redirect: 'error',
        signal: AbortSignal.timeout(15_000),
      });
    } catch {
      throw new Error(apiError);
    }
  }

  async function token(body: Record<string, string>): Promise<IssuedSession | undefined> {
    const response = await post('/v1/auth/extension/token', body);
    if (response.status !== 200 && response.status !== 400) throw new Error(apiError);

    let data: unknown;
    try {
      data = await response.json();
    } catch {
      throw new Error(apiError);
    }
    if (response.status === 400) {
      if (typeof data === 'object' && data !== null &&
          'error' in data && data.error === 'invalid_grant') {
        return undefined;
      }
      throw new Error(apiError);
    }
    return readSession(data);
  }

  return {
    async exchange({ code, codeVerifier, redirectUri }) {
      const session = await token({
        grant_type: 'authorization_code',
        code,
        code_verifier: codeVerifier,
        redirect_uri: redirectUri,
      });
      if (!session) throw new Error('FOGG sign-in expired. Try signing in again.');
      return session;
    },
    refresh: (refreshToken) => token({ grant_type: 'refresh_token', refresh_token: refreshToken }),
    async logout(refreshToken) {
      const response = await post('/v1/auth/extension/logout', { refresh_token: refreshToken });
      if (response.status !== 204) throw new Error(apiError);
    },
  };
}

export async function submitIdea(apiOrigin: string, accessToken: string, capture: IdeaCapture): Promise<void> {
  let response: Response;
  try {
    response = await fetch(new URL('/v1/ideas', apiOrigin), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${accessToken}` },
      body: JSON.stringify(capture),
      cache: 'no-store',
      credentials: 'omit',
      redirect: 'error',
      signal: AbortSignal.timeout(15_000),
    });
  } catch {
    throw new Error('Could not save this idea. Check your connection and try again.');
  }
  if (response.status !== 200 && response.status !== 201) {
    throw new Error(response.status === 401
      ? 'Your FOGG session expired. Sign in again.'
      : 'Could not save this idea. Try again.');
  }
}
