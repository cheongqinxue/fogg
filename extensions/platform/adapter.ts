export interface AuthorizationBrowser {
  getRedirectUrl(): string;
  launchAuthorization(url: string): Promise<string | undefined>;
}

export interface RefreshCredential {
  token: string;
  rotationPending?: true;
}

export interface CredentialStore {
  read(): Promise<RefreshCredential | undefined>;
  write(credential: RefreshCredential): Promise<void>;
  clear(): Promise<void>;
}
