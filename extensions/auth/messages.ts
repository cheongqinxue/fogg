import type { SessionStatus } from './session.js';

export type AuthAction = 'status' | 'signIn' | 'signOut';
export type PopupAction = AuthAction | { type: 'assistantEnabled'; enabled: boolean };

export type AuthReply =
  | { status: SessionStatus; captureMessage?: string; assistantEnabled?: boolean }
  | { error: string };

export function isAuthAction(value: unknown): value is AuthAction {
  return value === 'status' || value === 'signIn' || value === 'signOut';
}

export function isPopupAction(value: unknown): value is PopupAction {
  if (isAuthAction(value)) return true;
  return typeof value === 'object' && value !== null && 'type' in value &&
    value.type === 'assistantEnabled' && 'enabled' in value && typeof value.enabled === 'boolean';
}
