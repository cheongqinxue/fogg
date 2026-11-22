import type { AuthorizationBrowser } from '../platform/adapter.js';

export interface AuthorizationCode {
  code: string;
  codeVerifier: string;
  redirectUri: string;
  flowId: string;
}

export const signInError = 'Could not sign in to FOGG. Try again.';

function base64Url(bytes: Uint8Array): string {
  return btoa(String.fromCharCode(...bytes))
    .replace(/\+/g, '-')
    .replace(/\//g, '_')
    .replace(/=+$/, '');
}

function randomValue(): string {
  return base64Url(crypto.getRandomValues(new Uint8Array(32)));
}

export async function authorize(
  browser: AuthorizationBrowser,
  webOrigin: string,
  clientId: string,
): Promise<AuthorizationCode> {
  const redirectUri = browser.getRedirectUrl();
  const expected = new URL(redirectUri);
  const state = randomValue();
  const flowId = randomValue();
  const codeVerifier = randomValue();
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(codeVerifier));
  const url = new URL('/auth/extension', webOrigin);
  url.search = new URLSearchParams({
    client_id: clientId,
    redirect_uri: redirectUri,
    state,
    code_challenge: base64Url(new Uint8Array(digest)),
    code_challenge_method: 'S256',
    flow_id: flowId,
  }).toString();

  try {
    const callback = await browser.launchAuthorization(url.href);
    if (!callback) throw new Error();
    const result = new URL(callback);
    const states = result.searchParams.getAll('state');
    const codes = result.searchParams.getAll('code');
    if (
      result.origin !== expected.origin ||
      result.pathname !== expected.pathname ||
      result.username ||
      result.password ||
      result.hash ||
      result.searchParams.has('error') ||
      states.length !== 1 ||
      states[0] !== state ||
      codes.length !== 1 ||
      !codes[0]
    ) {
      throw new Error();
    }
    return { code: codes[0], codeVerifier, redirectUri, flowId };
  } catch {
    // Browser errors may include the authorization URL.
    throw new Error(signInError);
  }
}
