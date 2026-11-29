import type {
  ChatMessage,
  LayoutCache,
  LayoutDocument,
  LayoutSyncResult,
  IdeaItem,
  MessageHistoryPage,
  SavedItinerary,
  SavedTrip,
  SerializedLangChainMessage,
  StreamEvent,
  ToolReadiness,
  SyncStatus,
  Viewport,
} from "./types";
import { layoutHash } from "./layout";

const API_BASE = "/api";
let session: AuthSession | null = null;
const unauthorizedListeners = new Set<() => void>();

export function setAgentSession(value: AuthSession | null): void { session = value; }
export function onSessionUnauthorized(callback: () => void): () => void {
  unauthorizedListeners.add(callback);
  return () => unauthorizedListeners.delete(callback);
}

function clearUnauthorizedSession(): void {
  session = null;
  for (const callback of unauthorizedListeners) callback();
}

function userPath(): string {
  if (!session) throw new AgentError("Please sign in.");
  return `/v1/users/${encodeURIComponent(session.accountId)}`;
}

async function agentFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers);
  const response = await fetch(`${API_BASE}${path}`, { ...init, headers, credentials: "same-origin" });
  if (response.status === 401 && path.startsWith("/v1/") && !path.startsWith("/v1/auth/")) {
    clearUnauthorizedSession();
  }
  return response;
}

export interface AuthSession { accountId: string }
export interface ExtensionAuthRequest {
  client_id: string;
  redirect_uri: string;
  state: string;
  code_challenge: string;
  code_challenge_method: "S256";
  flow_id: string;
}

export async function authenticate(mode: "login" | "register", body: Record<string, unknown>): Promise<AuthSession> {
  const response = await agentFetch(`/v1/auth/${mode}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (!response.ok) throw new AgentError(mode === "login" ? "Sign-in failed. Check your details and try again." : "Account creation failed. Check your details and try again.", response.status);
  const data: unknown = await response.json();
  if (!data || typeof data !== "object") throw new AgentError("Invalid authentication response.");
  const row = data as Record<string, unknown>;
  if (typeof row.account_id !== "string" || !row.account_id) throw new AgentError("Invalid authentication response.");
  const value = { accountId: row.account_id };
  setAgentSession(value);
  try {
    const verifiedAccountId = await verifySession();
    if (verifiedAccountId !== value.accountId) throw new AgentError("Session verification failed. Please sign in again.");
  }
  catch (error) { setAgentSession(null); throw error; }
  return value;
}

async function verifySession(signal?: AbortSignal): Promise<string | null> {
  const response = await agentFetch("/v1/auth/session", { signal });
  if (response.status === 401) return null;
  if (!response.ok) throw new AgentError("Session verification failed. Please sign in again.", response.status);
  const data: unknown = await response.json();
  if (!data || typeof data !== "object" || typeof (data as { account_id?: unknown }).account_id !== "string") throw new AgentError("Invalid session response.");
  return (data as { account_id: string }).account_id;
}

export async function restoreSession(): Promise<AuthSession | null> {
  setAgentSession(null);
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 8000);
  try {
    const accountId = await verifySession(controller.signal);
    if (!accountId) return null;
    const value = { accountId };
    setAgentSession(value);
    return value;
  } catch (error) { setAgentSession(null); throw error; }
  finally { clearTimeout(timeout); }
}

export async function logout(): Promise<void> {
  try {
    const response = await agentFetch("/v1/auth/session", { method: "DELETE" });
    if (!response.ok && response.status !== 401) throw new AgentError("Could not sign out. Please try again.", response.status);
  } catch { throw new AgentError("Could not sign out. Please try again."); }
  setAgentSession(null);
}

export class AgentError extends Error {
  constructor(message: string, readonly status?: number) { super(message); }
}

export async function authorizeExtension(request: ExtensionAuthRequest): Promise<string> {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 12000);
  let response: Response;
  try {
    response = await agentFetch("/v1/auth/extension/authorize", {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify({
        client_id: request.client_id,
        redirect_uri: request.redirect_uri,
        state: request.state,
        code_challenge: request.code_challenge,
        code_challenge_method: request.code_challenge_method,
      }),
      signal: controller.signal,
    });
  } catch {
    throw new AgentError("Could not connect the Travel Agent extension. Please try again.");
  } finally { clearTimeout(timeout); }
  if (!response.ok) {
    if (response.status === 401) throw new AgentError("Sign in to connect the Travel Agent extension.", 401);
    if (response.status === 400) throw new AgentError("This extension sign-in request is invalid. Start again from the extension.", 400);
    throw new AgentError("Could not connect the Travel Agent extension. Please try again.", response.status);
  }
  const data: unknown = await response.json();
  if (!data || typeof data !== "object" || typeof (data as { redirect_url?: unknown }).redirect_url !== "string" || !(data as { redirect_url: string }).redirect_url) {
    throw new AgentError("The server returned an invalid extension redirect.");
  }
  return (data as { redirect_url: string }).redirect_url;
}

export async function deliverExtensionAuthorization(request: ExtensionAuthRequest, callbackUrl: string): Promise<void> {
  let callback: URL;
  let redirect: URL;
  try {
    callback = new URL(callbackUrl);
    redirect = new URL(request.redirect_uri);
  } catch { throw new AgentError("The server returned an invalid extension callback."); }
  if (redirect.protocol !== "https:" || !redirect.hostname.endsWith(".chromiumapp.org") ||
      callback.origin !== redirect.origin || callback.pathname !== redirect.pathname ||
      callback.username || callback.password || callback.hash ||
      callback.searchParams.getAll("state").length !== 1 ||
      callback.searchParams.get("state") !== request.state ||
      callback.searchParams.getAll("code").length !== 1 || !callback.searchParams.get("code")) {
    throw new AgentError("The server returned an invalid extension callback.");
  }
  const extensionId = redirect.hostname.slice(0, -".chromiumapp.org".length);
  const runtime = (globalThis as typeof globalThis & {
    chrome?: { runtime?: { sendMessage: (id: string, message: unknown, callback: (reply: unknown) => void) => void; lastError?: { message?: string } } };
  }).chrome?.runtime;
  if (!runtime?.sendMessage) throw new AgentError("This browser cannot finish extension sign-in.");
  await new Promise<void>((resolve, reject) => {
    runtime.sendMessage(extensionId, {
      type: "fogg.authorization_callback",
      flow_id: request.flow_id,
      callback_url: callback.href,
    }, (reply) => {
      if (runtime.lastError) reject(new AgentError("Could not return the sign-in to the extension."));
      else if (!reply || typeof reply !== "object" || (reply as { accepted?: unknown }).accepted !== true) reject(new AgentError("The extension did not accept the sign-in."));
      else resolve();
    });
  });
}

export async function fetchToolReadiness(signal?: AbortSignal): Promise<ToolReadiness[]> {
  const body = await requestJson("/v1/tools/status", { signal });
  if (body.api_server !== "ready" || !Array.isArray(body.tools)) throw new AgentError("Invalid tool status response.");
  return body.tools.map((item: unknown) => {
    if (!item || typeof item !== "object") throw new AgentError("Invalid tool status response.");
    const row = item as Record<string, unknown>;
    if (typeof row.name !== "string" || typeof row.description !== "string" || typeof row.active !== "boolean" || !Array.isArray(row.credentials) || (row.status !== "ready" && row.status !== "needs_configuration")) throw new AgentError("Invalid tool status response.");
    const credentials = row.credentials.map((value: unknown) => {
      if (!value || typeof value !== "object") throw new AgentError("Invalid tool credentials response.");
      const credential = value as Record<string, unknown>;
      if (typeof credential.provider !== "string" || typeof credential.label !== "string" || typeof credential.configured !== "boolean") throw new AgentError("Invalid tool credentials response.");
      return { provider: credential.provider, label: credential.label, configured: credential.configured };
    });
    return { name: row.name, description: row.description, active: row.active, credentials, status: row.status, ...(typeof row.message === "string" ? { message: row.message } : {}) };
  });
}

export async function setToolActive(name: string, active: boolean): Promise<void> {
  await requestJson(`/v1/tools/${encodeURIComponent(name)}/active`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ active }) });
}

export async function saveToolCredentials(credentials: Record<string, string>): Promise<void> {
  const response = await agentFetch("/v1/tools/credentials", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ credentials }) });
  if (!response.ok) throw new AgentError(`Could not save credentials (HTTP ${response.status}).`);
}

async function requestJson(
  path: string,
  init?: RequestInit,
): Promise<Record<string, unknown>> {
  const response = await agentFetch(path, {
    ...init,
    headers: { Accept: "application/json", ...init?.headers },
  });
  if (!response.ok) {
    const detail = (await response.text()).slice(0, 180);
    throw new AgentError(
      `Agent request failed (${response.status})${detail ? `: ${detail}` : ""}`,
    );
  }
  const body: unknown = await response.json();
  if (!body || typeof body !== "object")
    throw new AgentError("Agent returned an invalid response.");
  return body as Record<string, unknown>;
}

export async function fetchHistory(cursor?: string, signal?: AbortSignal): Promise<MessageHistoryPage> {
  const query = cursor ? `?cursor=${encodeURIComponent(cursor)}` : "";
  const body = await requestJson(`${userPath()}/messages${query}`, { signal });
  if (!Array.isArray(body.messages))
    return { messages: [], has_more: false, next_cursor: null };
  const messages = body.messages.flatMap((item: unknown): ChatMessage[] => {
    if (!item || typeof item !== "object") return [];
    const row = item as {
      id?: unknown;
      role?: unknown;
      text?: unknown;
      timestamp?: unknown;
      message?: unknown;
    };
    const role = row.role;
    if (
      typeof row.id !== "string" ||
      !(role === "user" || role === "assistant" || role === "system" || role === "tool" || role === "function" || role === "chat") ||
      typeof row.text !== "string" ||
      typeof row.timestamp !== "string"
    )
      return [];

    let serializedMessage: SerializedLangChainMessage | undefined;
    if (row.message && typeof row.message === "object") {
      const raw = row.message as Record<string, unknown>;
      if (typeof raw.type === "string" && raw.data && typeof raw.data === "object" && !Array.isArray(raw.data)) {
        const data = raw.data as Record<string, unknown>;
        if (Object.hasOwn(data, "content")) {
          serializedMessage = raw as unknown as SerializedLangChainMessage;
        }
      }
    }
    const additionalKwargs = serializedMessage?.data.additional_kwargs;
    const notificationSource = additionalKwargs?.lc_source;
    const isNotification = typeof notificationSource === "string";
    return [{
      id: row.id,
      role,
      text: row.text,
      timestamp: row.timestamp,
      source: "history",
      ...(serializedMessage ? { message: serializedMessage } : {}),
      ...(isNotification ? {
        notification: {
          source: notificationSource,
          ...(additionalKwargs && Object.hasOwn(additionalKwargs, "lc_data") ? { data: additionalKwargs.lc_data } : {}),
        },
      } : {}),
    }];
  });
  return {
    messages,
    has_more: body.has_more === true,
    next_cursor: typeof body.next_cursor === "string" ? body.next_cursor : null,
  };
}

export async function fetchSavedItineraries(signal?: AbortSignal): Promise<SavedTrip[]> {
  const body = await requestJson(`${userPath()}/itineraries`, { signal });
  if (!Array.isArray(body.trips)) throw new AgentError("Invalid saved itineraries response.");
  return body.trips.flatMap((value: unknown): SavedTrip[] => {
    if (!value || typeof value !== "object") return [];
    const row = value as Record<string, unknown>;
    if (typeof row.trip_id !== "string" || !row.trip_id || typeof row.name !== "string" || !Array.isArray(row.itineraries)) return [];
    const itineraries = row.itineraries.flatMap((item: unknown): SavedItinerary[] => {
      if (!item || typeof item !== "object") return [];
      const itinerary = item as Record<string, unknown>;
      if (typeof itinerary.itinerary_version_id !== "string" || !itinerary.itinerary_version_id || (itinerary.status !== "valid" && itinerary.status !== "broken" && itinerary.status !== "superseded")) return [];
      return [{
        itinerary_version_id: itinerary.itinerary_version_id,
        name: typeof itinerary.name === "string" ? itinerary.name : null,
        status: itinerary.status as SavedItinerary["status"],
      }];
    });
    return [{
      trip_id: row.trip_id,
      name: row.name,
      starts_on: typeof row.starts_on === "string" ? row.starts_on : null,
      ends_on: typeof row.ends_on === "string" ? row.ends_on : null,
      head_itinerary_version_id: typeof row.head_itinerary_version_id === "string" ? row.head_itinerary_version_id : null,
      itineraries,
    }];
  });
}

export async function fetchIdeas(signal?: AbortSignal): Promise<IdeaItem[]> {
  const body = await requestJson("/v1/ideas", { signal });
  if (!Array.isArray(body.items)) throw new AgentError("Invalid ideas response.");
  return body.items.flatMap((value: unknown): IdeaItem[] => {
    if (!value || typeof value !== "object") return [];
    const row = value as Record<string, unknown>;
    const kind = row.kind;
    const status = row.status;
    if (typeof row.idea_id !== "string" || !row.idea_id ||
        !(kind === "page" || kind === "link" || kind === "image" || kind === "video" || kind === "place") ||
        !(status === "quarantined" || status === "checking" || status === "pending_enrichment" || status === "enriching" || status === "ready" || status === "fail_check" || status === "enrichment_failed") ||
        typeof row.source_url !== "string") return [];
    const enrichment = row.enrichment && typeof row.enrichment === "object" ? row.enrichment as Record<string, unknown> : {};
    const safeUrl = (input: unknown): string | null => {
      if (typeof input !== "string") return null;
      try { const url = new URL(input); return url.protocol === "https:" || url.protocol === "http:" ? url.href : null; }
      catch { return null; }
    };
    return [{
      idea_id: row.idea_id,
      kind,
      source_url: safeUrl(row.source_url) ?? "",
      media_url: safeUrl(row.media_url),
      page_url: safeUrl(row.page_url),
      page_title: typeof row.page_title === "string" ? row.page_title : null,
      status,
      failure_reason: typeof row.failure_reason === "string" ? row.failure_reason : null,
      enrichment: {
        caption: typeof enrichment.caption === "string" ? enrichment.caption : null,
        location_name: typeof enrichment.location_name === "string" ? enrichment.location_name : null,
        location_country: typeof enrichment.location_country === "string" ? enrichment.location_country : null,
      },
      created_at: typeof row.created_at === "string" ? row.created_at : "",
    }];
  });
}

export async function clearHistory(): Promise<void> {
  const response = await agentFetch(`${userPath()}/messages`, { method: "DELETE" });
  if (!response.ok) throw new AgentError(`Could not clear conversation (HTTP ${response.status}).`);
}

export async function* streamChat(
  message: string,
  clientContext: Record<string, unknown>,
): AsyncGenerator<StreamEvent> {
  const response = await agentFetch(`${userPath()}/chat/stream`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      Accept: "text/event-stream",
    },
    body: JSON.stringify({ message, client_context: clientContext }),
  });
  if (!response.ok || !response.body) {
    const detail = (await response.text()).slice(0, 180);
    throw new AgentError(
      `Chat request failed (${response.status})${detail ? `: ${detail}` : ""}`,
    );
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    while (true) {
      const { value, done } = await reader.read();
      buffer += decoder.decode(value, { stream: !done }).replace(/\r\n/g, "\n");
      let boundary = buffer.indexOf("\n\n");
      while (boundary >= 0) {
        const frame = buffer.slice(0, boundary);
        buffer = buffer.slice(boundary + 2);
        const data = frame
          .split("\n")
          .filter((line) => line.startsWith("data:"))
          .map((line) => line.slice(5).trimStart())
          .join("\n");
        if (data) {
          try {
            const parsed = JSON.parse(data) as StreamEvent;
            if (parsed && typeof parsed.type === "string") yield parsed;
          } catch {
            // Ignore malformed SSE frames and continue consuming the stream.
          }
        }
        boundary = buffer.indexOf("\n\n");
      }
      if (done) break;
    }
  } finally {
    reader.releaseLock();
  }
}

export async function syncLayout(
  body: Record<string, unknown>,
): Promise<LayoutSyncResult> {
  return (await requestJson(`${userPath()}/layout/sync`, {
    method: "POST",
    headers: { "Content-Type": "application/json; charset=utf-8" },
    body: JSON.stringify(body),
  })) as unknown as LayoutSyncResult;
}

export function viewportFromLayout(layout: LayoutDocument): Viewport {
  const { center, zoom, label } = layout.map.viewport;
  return {
    latitude: center.lat,
    longitude: center.lng,
    zoom,
    label:
      label ??
      (Math.abs(center.lat - 1.3521) < 0.0001 &&
      Math.abs(center.lng - 103.8198) < 0.0001
        ? "Singapore"
        : undefined),
  };
}

export function viewportPayload(viewport: Viewport) {
  return {
    center: { lat: viewport.latitude, lng: viewport.longitude },
    zoom: viewport.zoom,
    ...(viewport.label ? { label: viewport.label } : {}),
  };
}

export async function chatContext(
  cache: LayoutCache,
  viewport: Viewport,
  status: SyncStatus,
  chatMode: "preview" | "expanded",
) {
  const layout: LayoutDocument = {
    ...cache.layout,
    chrome: { chat: { mode: chatMode } },
  };
  return {
    schema_version: cache.layout.schema_version,
    revision: cache.revision,
    layout_hash: await layoutHash(layout),
    sync_status: status,
    viewport_summary: viewportPayload(viewport),
    chat: { mode: chatMode },
    capabilities: ["map.set_viewport"],
  };
}

export type { LayoutDocument, Viewport };
