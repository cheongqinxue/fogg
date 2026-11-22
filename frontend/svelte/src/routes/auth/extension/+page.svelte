<script lang="ts">
  import { onMount } from "svelte";
  import ExtensionAuthGate from "../../../components/ExtensionAuthGate.svelte";
  import type { ExtensionAuthRequest } from "../../../lib/agent";
  import { redirectToCanonicalWebOrigin } from "../../../lib/web-origin";

  let ready = $state(false);
  let request = $state<ExtensionAuthRequest | null>(null);
  let invalid = $state(false);

  onMount(() => {
    if (redirectToCanonicalWebOrigin()) return;
    const params = new URLSearchParams(window.location.search);
    const clientId = params.get("client_id");
    const redirectUri = params.get("redirect_uri");
    const state = params.get("state");
    const codeChallenge = params.get("code_challenge");
    const codeChallengeMethod = params.get("code_challenge_method");
    const flowId = params.get("flow_id");
    if (clientId && redirectUri && state && codeChallenge && codeChallengeMethod === "S256" && flowId) {
      request = {
        client_id: clientId,
        redirect_uri: redirectUri,
        state,
        code_challenge: codeChallenge,
        code_challenge_method: "S256",
        flow_id: flowId,
      };
    } else {
      invalid = true;
    }
    ready = true;
  });
</script>

{#if ready}
  <ExtensionAuthGate extensionRequest={request} invalidExtensionRequest={invalid} />
{:else}
  <main class="extension-auth-screen"><section class="extension-auth-card"><h1>fogg<span>.</span></h1><p>Preparing extension sign-in…</p></section></main>
{/if}

<style>
  .extension-auth-screen { min-height: 100vh; display: grid; place-items: center; padding: 24px; background: #f4f3ef; color: #17211f; font-family: system-ui, sans-serif; }
  .extension-auth-card { width: min(100%, 380px); padding: 32px; border-radius: 14px; background: white; box-shadow: 0 12px 40px #17211f12; }
  h1 { margin: 0; font-size: 36px; letter-spacing: -2px; }
  h1 span { color: #db744b; }
</style>
