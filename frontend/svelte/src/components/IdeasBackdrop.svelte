<script lang="ts">
  import { ArrowUpRight, Image, Lightbulb, Shuffle } from "@lucide/svelte";
  import type { IdeaItem } from "../lib/types";

  let { ideas, status, currentId, onNext, onRetry }: {
    ideas: IdeaItem[];
    status: "loading" | "ready" | "error";
    currentId: string;
    onNext: () => void;
    onRetry: () => void;
  } = $props();

  const current = $derived(ideas.find((idea) => idea.idea_id === currentId) ?? ideas[0]);
  const visualIdeas = $derived(ideas.filter((idea) => idea.media_url && (idea.kind === "image" || idea.kind === "video")));
  let failedMediaId = $state("");
  let mediaBounds = $state({ width: 0, height: 0 });
  const hasMedia = $derived(Boolean(current?.media_url && failedMediaId !== current.idea_id));
  const title = $derived(current?.enrichment.location_name || current?.page_title || "A place to dream about");
  const caption = $derived(current?.enrichment.caption || current?.enrichment.location_country || "Saved for a future adventure");
  const source = $derived(current?.page_url || current?.source_url || "");

  function setMediaBounds(width: number, height: number): void {
    if (!Number.isFinite(width) || !Number.isFinite(height) || width <= 0 || height <= 0) return;
    const upscaleLimit = 1.15;
    mediaBounds = { width: Math.round(width * upscaleLimit), height: Math.round(height * upscaleLimit) };
  }

  function imageLoaded(event: Event): void {
    const image = event.currentTarget;
    if (image instanceof HTMLImageElement) setMediaBounds(image.naturalWidth, image.naturalHeight);
  }

  function videoLoaded(event: Event): void {
    const video = event.currentTarget;
    if (video instanceof HTMLVideoElement) setMediaBounds(video.videoWidth, video.videoHeight);
  }
</script>

<section class="ideas-backdrop" aria-label="Travel ideas">
  {#if current && hasMedia}
    {#if current.kind === "video"}
      <video class="ideas-media ideas-media-main" style={`--idea-display-width:${mediaBounds.width ? `${mediaBounds.width}px` : "auto"};--idea-display-height:${mediaBounds.height ? `${mediaBounds.height}px` : "auto"}`} src={current.media_url ?? undefined} autoplay muted loop playsinline onloadedmetadata={videoLoaded} onerror={() => { failedMediaId = current.idea_id; }}></video>
    {:else}
      <img class="ideas-media ideas-media-blur" src={current.media_url ?? undefined} alt="" aria-hidden="true" onerror={() => {}} />
      <img class="ideas-media ideas-media-main" style={`--idea-display-width:${mediaBounds.width ? `${mediaBounds.width}px` : "auto"};--idea-display-height:${mediaBounds.height ? `${mediaBounds.height}px` : "auto"}`} src={current.media_url ?? undefined} alt={title} onload={imageLoaded} onerror={() => { failedMediaId = current.idea_id; }} />
    {/if}
    <div class="ideas-shade"></div>
    <div class="idea-caption" aria-live="polite">
      <div class="idea-caption-top"><span><Lightbulb size={15} /> A saved idea</span>{#if visualIdeas.length > 1}<span>{visualIdeas.findIndex((idea) => idea.idea_id === current.idea_id) + 1} / {visualIdeas.length}</span>{/if}</div>
      <h1>{title}</h1>
      <p>{caption}</p>
      <div class="idea-caption-actions">
        {#if source}<a href={source} target="_blank" rel="noreferrer">Source <ArrowUpRight size={14} /></a>{/if}
        {#if visualIdeas.length > 1}<button type="button" onclick={onNext}><Shuffle size={14} /> Another idea</button>{/if}
      </div>
    </div>
  {:else}
    <div class="ideas-empty" role={status === "error" ? "alert" : "status"}>
      <div class="ideas-empty-icon"><Image size={25} /></div>
      {#if status === "loading"}
        <h1>Finding your ideas…</h1><p>Your saved places will appear here.</p>
      {:else if status === "error"}
        <h1>Your ideas couldn’t load</h1><p>Check your connection and try again.</p><button type="button" onclick={onRetry}>Try again</button>
      {:else if current}
        <h1>{title}</h1><p>{caption}</p>
        {#if source}<a href={source} target="_blank" rel="noreferrer">Open saved source <ArrowUpRight size={14} /></a>{/if}
      {:else}
        <h1>Your next trip starts with an idea</h1><p>Save a photo or place with the Travel Agent browser extension and it will show up here.</p>
      {/if}
    </div>
  {/if}
</section>

<style>
  .ideas-backdrop { position: absolute; inset: 0; z-index: 0; overflow: hidden; background: radial-gradient(ellipse at 70% 20%, #68786b 0, #303d3b 44%, #151f22 100%); color: #fff; }
  .ideas-media { position: absolute; left: 50%; top: 50%; }
  .ideas-media-blur { width: 100%; height: 100%; object-fit: cover; transform: translate(-50%, -50%) scale(1.025); filter: blur(18px) brightness(.48) saturate(.82); }
  .ideas-media-main { z-index: 1; width: var(--idea-display-width, auto); height: var(--idea-display-height, auto); max-width: 100vw; max-height: 100dvh; object-fit: contain; transform: translate(-50%, -50%); animation: idea-arrive .9s cubic-bezier(.2,.7,.2,1) both; }
  .ideas-shade { position: absolute; z-index: 2; inset: 0; background: linear-gradient(180deg, rgba(7,13,15,.2), transparent 36%, rgba(7,13,15,.06) 55%, rgba(7,13,15,.72) 100%); pointer-events: none; }
  .idea-caption { position: absolute; z-index: 3; left: clamp(22px, 5vw, 76px); bottom: calc(var(--chat-occupied-height, 260px) + 24px); width: min(720px, calc(100% - 44px)); text-shadow: 0 2px 18px rgba(0,0,0,.45); animation: caption-arrive .6s .12s ease both; }
  .idea-caption-top { display: flex; gap: 18px; align-items: center; margin-bottom: 14px; font-size: 14px; letter-spacing: .04em; color: rgba(255,255,255,.86); }
  .idea-caption-top span, .idea-caption-actions a, .idea-caption-actions button { display: inline-flex; align-items: center; gap: 7px; }
  .idea-caption h1 { margin: 0; font-size: clamp(36px, 6.4vw, 78px); line-height: .98; letter-spacing: -.045em; font-weight: 650; max-width: 13ch; }
  .idea-caption p { margin: 13px 0 18px; font-size: clamp(17px, 2vw, 23px); line-height: 1.4; max-width: 42ch; color: rgba(255,255,255,.91); }
  .idea-caption-actions { display: flex; gap: 10px; }
  .idea-caption-actions a, .idea-caption-actions button, .ideas-empty button, .ideas-empty a { min-height: 38px; padding: 8px 13px; border: 1px solid rgba(255,255,255,.3); border-radius: 999px; color: white; background: rgba(16,24,24,.36); text-decoration: none; font: inherit; font-size: 14px; backdrop-filter: blur(12px); cursor: pointer; }
  .ideas-empty { position: absolute; inset: 0; display: flex; flex-direction: column; align-items: center; justify-content: center; padding: 24px; text-align: center; color: rgba(255,255,255,.94); }
  .ideas-empty-icon { display: grid; place-items: center; width: 56px; height: 56px; margin-bottom: 10px; border-radius: 18px; background: rgba(255,255,255,.13); }
  .ideas-empty h1 { margin: 8px 0; font-size: clamp(27px, 4vw, 42px); }
  .ideas-empty p { max-width: 430px; margin: 4px 0 18px; color: rgba(255,255,255,.77); line-height: 1.5; }
  .ideas-empty a { display: inline-flex; align-items: center; gap: 6px; }
  @keyframes idea-arrive { from { opacity: .65; } to { opacity: 1; } }
  @keyframes caption-arrive { from { transform: translateY(12px); opacity: 0; } to { transform: translateY(0); opacity: 1; } }
  @media (max-width: 640px) { .idea-caption { left: 20px; bottom: calc(var(--chat-occupied-height, 260px) + 20px + env(safe-area-inset-bottom)); width: calc(100% - 40px); } .idea-caption h1 { font-size: clamp(35px, 11vw, 56px); } }
  @media (prefers-reduced-motion: reduce) { .ideas-media, .idea-caption { animation: none; } }
</style>
