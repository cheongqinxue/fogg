<script lang="ts">
  import { onMount } from "svelte";
  import { authenticate, authorizeExtension, deliverExtensionAuthorization, logout, restoreSession, type AuthSession, type ExtensionAuthRequest } from "../lib/agent";

  let { extensionRequest, invalidExtensionRequest = false }: { extensionRequest: ExtensionAuthRequest | null; invalidExtensionRequest?: boolean } = $props();
  let session = $state<AuthSession | null>(null);
  let checking = $state(true);
  let submitting = $state(false);
  let authorizing = $state(false);
  let error = $state("");
  let completed = $state(false);
  let email = $state("");
  let password = $state("");

  onMount(() => {
    void restoreSession().then(async (value) => {
      session = value;
      checking = false;
      if (value) await continueExtension();
    }).catch(() => {
      session = null;
      checking = false;
      error = "Could not verify your session. You can still sign in.";
    });
  });

  async function continueExtension(): Promise<void> {
    if (!extensionRequest || authorizing) return;
    authorizing = true;
    error = "";
    try {
      const callbackUrl = await authorizeExtension(extensionRequest);
      await deliverExtensionAuthorization(extensionRequest, callbackUrl);
      completed = true;
    } catch (cause) {
      const failure = cause as Error & { status?: number };
      if (failure.status === 401) session = null;
      error = failure.message || "Could not connect the extension.";
    } finally {
      authorizing = false;
    }
  }

  async function submit(event: SubmitEvent): Promise<void> {
    event.preventDefault();
    if (submitting || authorizing) return;
    submitting = true;
    error = "";
    try {
      session = await authenticate("login", { email: email.trim(), password });
      password = "";
      await continueExtension();
    } catch (cause) {
      error = cause instanceof Error ? cause.message : "Could not sign in. Check your details and try again.";
    } finally {
      submitting = false;
    }
  }

  async function signOut(): Promise<void> {
    try {
      await logout();
      session = null;
      error = "";
    } catch (cause) {
      error = cause instanceof Error ? cause.message : "Could not sign out.";
    }
  }
</script>

<main class="screen">
  <section class="card" aria-label="Connect FOGG extension">
    <h1>fogg<span>.</span></h1>
    {#if checking}
      <p>Checking your session…</p>
    {:else if invalidExtensionRequest || !extensionRequest}
      <h2>Can’t connect the extension</h2>
      <p role="alert">This sign-in request is invalid. Start again from the extension.</p>
      <a href="/">Return to FOGG</a>
    {:else if session}
      <h2>{completed ? "Extension connected" : "Connecting extension"}</h2>
      <p>{error || (completed ? "You can close this tab and return to the extension." : "Finishing sign-in securely…")}</p>
      {#if error}<button type="button" disabled={authorizing} onclick={() => void continueExtension()}>{authorizing ? "Connecting…" : "Try again"}</button>{/if}
      <button class="secondary" type="button" disabled={authorizing || submitting} onclick={() => void signOut()}>Sign out</button>
    {:else}
      <h2>Sign in to connect your extension</h2>
      <form onsubmit={submit}>
        <label>Email<input type="email" bind:value={email} required autocomplete="email" /></label>
        <label>Password<input type="password" bind:value={password} required autocomplete="current-password" /></label>
        {#if error}<p class="error" role="alert">{error}</p>{/if}
        <button type="submit" disabled={submitting || authorizing}>{submitting ? "Signing in…" : authorizing ? "Connecting…" : "Sign in"}</button>
      </form>
      <a href="/">Create an account or return to FOGG</a>
    {/if}
  </section>
</main>

<style>
  :global(body) { margin: 0; }
  .screen { min-height: 100vh; display: grid; place-items: center; padding: 24px; box-sizing: border-box; background: #f4f3ef; color: #17211f; font-family: system-ui, sans-serif; }
  .card { width: min(100%, 380px); padding: 32px; box-sizing: border-box; border-radius: 14px; background: #fff; box-shadow: 0 12px 40px #17211f12; }
  h1 { margin: 0 0 24px; font-size: 36px; letter-spacing: -2px; }
  h1 span { color: #db744b; }
  h2 { margin: 0 0 20px; font-size: 20px; }
  form { display: grid; gap: 16px; margin: 20px 0; }
  label { display: grid; gap: 6px; font-size: 14px; font-weight: 600; }
  input { width: 100%; box-sizing: border-box; padding: 11px 12px; border: 1px solid #cbd1cd; border-radius: 7px; font: inherit; }
  button { width: 100%; padding: 11px 14px; border: 0; border-radius: 7px; background: #174b3c; color: white; font: inherit; font-weight: 650; cursor: pointer; }
  button:disabled { opacity: .65; cursor: wait; }
  button.secondary { margin-top: 10px; background: transparent; color: #174b3c; }
  a { color: #174b3c; font-size: 14px; }
  .error { color: #a22d26; }
</style>
