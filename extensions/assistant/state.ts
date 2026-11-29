export const assistantEnabledKey = 'fogg.assistant.enabled';

export function shouldShowOrb(assistantEnabled: boolean): boolean {
  return assistantEnabled;
}

export function isFrontendOrigin(pageUrl: string, frontendOrigin: string): boolean {
  try {
    return new URL(pageUrl).origin === new URL(frontendOrigin).origin;
  } catch {
    return false;
  }
}
