import type { CredentialStore, RefreshCredential } from '../platform/adapter.js';
import type { AuthorizationCode } from './authorization.js';

export interface AccessSession {
  accountId: string;
  accessToken: string;
  expiresAt: number;
}

export interface IssuedSession extends AccessSession {
  refreshToken: string;
}

export interface SessionApi {
  exchange(code: AuthorizationCode): Promise<IssuedSession>;
  refresh(token: string): Promise<IssuedSession | undefined>;
  logout(token: string): Promise<void>;
}

export type SessionStatus =
  | { signedIn: false; reconnect?: true }
  | { signedIn: true; accountId: string };

const expiryBufferMs = 30_000;

export class SessionManager {
  private access: AccessSession | undefined;
  private queue: Promise<unknown> = Promise.resolve();
  private checking: Promise<SessionStatus> | undefined;

  constructor(
    private readonly storage: CredentialStore,
    private readonly api: SessionApi,
    private readonly authorize: () => Promise<AuthorizationCode>,
  ) {}

  status(): Promise<SessionStatus> {
    this.checking ??= this.run<SessionStatus>(async () => {
      const credential = await this.storage.read();
      if (credential?.rotationPending) return { signedIn: false, reconnect: true };
      if (credential) await this.refresh(credential);
      return this.summary();
    }).finally(() => {
      this.checking = undefined;
    });
    return this.checking;
  }

  signIn(): Promise<SessionStatus> {
    return this.run(async () => {
      if (await this.restoreAccess()) return this.summary();

      const code = await this.authorize();
      await this.save(await this.api.exchange(code));
      return this.summary();
    });
  }

  signOut(): Promise<SessionStatus> {
    return this.run(async () => {
      const credential = await this.storage.read();
      if (credential) await this.api.logout(credential.token);
      this.access = undefined;
      await this.storage.clear();
      return this.summary();
    });
  }

  getAccessToken(): Promise<string | undefined> {
    return this.run(async () => (await this.restoreAccess())?.accessToken);
  }

  private run<T>(action: () => Promise<T>): Promise<T> {
    const next = this.queue.then(action);
    this.queue = next.catch(() => undefined);
    return next;
  }

  private summary(): SessionStatus {
    return this.access
      ? { signedIn: true, accountId: this.access.accountId }
      : { signedIn: false };
  }

  private async restoreAccess(): Promise<AccessSession | undefined> {
    if (this.access && this.access.expiresAt > Date.now() + expiryBufferMs) return this.access;
    this.access = undefined;

    const credential = await this.storage.read();
    if (credential && !credential.rotationPending) await this.refresh(credential);
    return this.access;
  }

  private async refresh(credential: RefreshCredential): Promise<void> {
    this.access = undefined;
    // A worker restart cannot tell whether an interrupted request rotated the token.
    await this.storage.write({ token: credential.token, rotationPending: true });
    const issued = await this.api.refresh(credential.token);
    if (issued) {
      await this.save(issued);
    } else {
      this.access = undefined;
      await this.storage.clear();
    }
  }

  private async save({ refreshToken, ...access }: IssuedSession): Promise<void> {
    await this.storage.write({ token: refreshToken });
    this.access = access;
  }
}
