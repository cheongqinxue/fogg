<script lang="ts">
  import { onMount } from "svelte";
  import { splitFlapMarkup, splitFlapStyles, startSplitFlap } from "../../../shared/mascot/split-flap";

  let { size = "header" }: { size?: "header" | "auth" | "chat" } = $props();
  let boardHost: HTMLDivElement;

  onMount(() => {
    if (!document.querySelector("style[data-travel-agent-board]")) {
      const style = document.createElement("style");
      style.dataset.travelAgentBoard = "true";
      style.textContent = splitFlapStyles;
      document.head.append(style);
    }
    boardHost.innerHTML = splitFlapMarkup;
    const board = boardHost.querySelector<HTMLElement>(".split-flap-board");
    if (!board) return;
    let stop = () => {};
    const animate = () => {
      if (board.dataset.animating !== "true") stop = startSplitFlap(board);
    };
    boardHost.addEventListener("pointerenter", animate);
    return () => {
      stop();
      boardHost.removeEventListener("pointerenter", animate);
    };
  });
</script>

<div class="travel-agent-board" class:board-auth={size === "auth"} class:board-chat={size === "chat"} role="img" aria-label="Travel Agent airport flip board">
  <div class="board-host" bind:this={boardHost}></div>
</div>

<style>
  .travel-agent-board { display: block; flex: none; width: 164px; aspect-ratio: 482 / 280; filter: drop-shadow(0 4px 9px #092d3540); }
  .board-host { width: 100%; height: 100%; }
  .board-auth { width: min(214px, 100%); margin: 0 auto 14px; }
  .board-chat { width: 108px; }
  @media (max-width: 640px) { .travel-agent-board { width: 132px; } .board-auth { width: min(194px, 100%); } }
</style>
