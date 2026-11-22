import type { SessionStatus } from './session.js';

export type AuthAction = 'status' | 'signIn' | 'signOut';

export type AuthReply =
  | { status: SessionStatus; captureMessage?: string }
  | { error: string };

export function isAuthAction(value: unknown): value is AuthAction {
  return value === 'status' || value === 'signIn' || value === 'signOut';
}
