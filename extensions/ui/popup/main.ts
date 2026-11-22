import type { AuthAction, AuthReply } from '../../auth/messages.js';

const labels: Record<AuthAction, string> = {
  status: 'Try again',
  signIn: 'Sign in to FOGG',
  signOut: 'Sign out',
};

const pendingMessages: Record<AuthAction, string> = {
  status: 'Checking your session…',
  signIn: 'Continue signing in on the FOGG website…',
  signOut: 'Signing out…',
};

export function startPopup(requestAuth: (action: AuthAction) => Promise<AuthReply>): void {
  const status = document.querySelector<HTMLParagraphElement>('#status')!;
  const actionButton = document.querySelector<HTMLButtonElement>('#action')!;
  const signOutButton = document.querySelector<HTMLButtonElement>('#sign-out')!;
  let nextAction: AuthAction = 'status';
  let closeTimer: ReturnType<typeof setInterval> | undefined;

  async function run(action: AuthAction): Promise<void> {
    status.textContent = pendingMessages[action];
    actionButton.disabled = signOutButton.disabled = true;

    try {
      const reply = await requestAuth(action);
      if ('error' in reply) throw new Error(reply.error);

      const { signedIn } = reply.status;
      const captureMessage = action === 'status' ? reply.captureMessage : undefined;
      const reconnect = !signedIn && reply.status.reconnect;
      nextAction = signedIn ? 'signOut' : 'signIn';
      signOutButton.hidden = !reconnect;
      if (action === 'signIn' && signedIn) {
        actionButton.hidden = true;
        signOutButton.hidden = true;
        status.textContent = 'Login Successful — Happy Travels! Closing in 3…';
        let seconds = 3;
        closeTimer = setInterval(() => {
          seconds -= 1;
          if (seconds <= 0) {
            if (closeTimer) clearInterval(closeTimer);
            window.close();
            return;
          }
          status.textContent = `Login Successful — Happy Travels! Closing in ${seconds}…`;
        }, 1000);
        return;
      }
      status.textContent = captureMessage ?? (signedIn ? 'Signed in to FOGG.' :
        reconnect ? 'Reconnect to FOGG to continue.' : 'Sign in with your FOGG account.');
    } catch {
      status.textContent = {
        status: 'Could not check your FOGG session. Try again.',
        signIn: 'Could not sign in to FOGG. Try again.',
        signOut: 'Could not confirm sign-out with FOGG. Try again.',
      }[action];
    } finally {
      actionButton.textContent = labels[nextAction];
      actionButton.hidden = false;
      actionButton.disabled = signOutButton.disabled = false;
    }
  }

  actionButton.addEventListener('click', () => void run(nextAction));
  signOutButton.addEventListener('click', () => void run('signOut'));
  void run('status');
}
