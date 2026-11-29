const FLAP_CHARACTERS = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 ';
const BOARD_LINES = ['TRAVEL', 'AGENT'];
const COLUMN_COUNT = 10;
const FLIP_DURATION_MS = 72;
const COLUMN_STAGGER_MS = 48;
const SECOND_ROW_DELAY_MS = 150;

function tileMarkup(target: string): string {
  const escapedTarget = target === ' ' ? '' : target;
  return `<span class="flap-tile" data-target="${escapedTarget}" data-current="${escapedTarget}"><span class="tile-glyph">${escapedTarget}</span></span>`;
}

export const splitFlapMarkup = `
  <div class="split-flap-board" aria-hidden="true">
    <span class="board-indicator"></span>
    <div class="board-rows">
      ${BOARD_LINES.map((line) => {
        const cells = Array.from({ length: COLUMN_COUNT }, (_, index) => tileMarkup(line[index] ?? ' ')).join('');
        return `<div class="board-row">${cells}</div>`;
      }).join('')}
    </div>
  </div>
`;

export const splitFlapStyles = `
  .split-flap-board { position:relative; display:grid; grid-template-columns:10.5% 1fr; grid-template-rows:1fr 1fr; align-items:center; width:100%; height:100%; padding-right:3%; box-sizing:border-box; perspective:500px; container-type:inline-size; }
  .board-indicator { position:absolute; left:2.1%; top:38.7%; width:6.1%; aspect-ratio:1; transform:translateY(-50%); border-radius:50%; background:transparent; }
  .board-indicator::before { content:''; position:absolute; z-index:0; inset:calc(6.7% - 3.2px); border-radius:50%; background:radial-gradient(circle,rgba(255,200,94,1) 0%,rgba(255,200,94,1) 48%,rgba(255,200,94,.92) 56%,rgba(255,194,81,.72) 70%,rgba(248,180,71,.42) 84%,rgba(237,165,60,.12) 96%,transparent 100%); filter:blur(1px); opacity:1; animation:indicator-glow-pulse 2.4s ease-in-out infinite; pointer-events:none; }
  .board-indicator::after { content:''; position:absolute; z-index:1; inset:9.5%; box-sizing:border-box; border:2px solid #464943; border-radius:50%; background:linear-gradient(145deg,#f3a842,#d8782e); box-shadow:inset 0 1px 2px #f8d08b; pointer-events:none; }
  .board-rows { grid-column:2; grid-row:1 / span 2; display:grid; grid-template-rows:1fr 1fr; row-gap:16%; height:39%; }
  .board-row { display:grid; grid-template-columns:repeat(10,minmax(0,1fr)); gap:.5%; min-height:0; }
  .flap-tile { position:relative; display:block; min-width:0; height:100%; overflow:hidden; box-sizing:border-box; border:1px solid #464940; border-radius:1.5px; background-image:linear-gradient(180deg,transparent 48%,#151713 49%,#151713 51%,transparent 52%),linear-gradient(105deg,#383a34 0%,#292b27 45%,#343630 100%); box-shadow:inset 0 1px 1px #66685a50,inset 0 -2px 3px #11130f90,0 1px 1px #0008; color:#c3c0b2; font:500 clamp(8px,9cqw,25px)/1 ui-monospace,SFMono-Regular,Consolas,monospace; text-align:left; text-shadow:0 1px 1px #0b0c0a; }
  .tile-glyph { position:absolute; inset:0; z-index:1; display:flex; align-items:center; padding:1.5px 0 0 7%; box-sizing:border-box; }
  .flap-tile::before { content:none; }
  .flap-tile.flipping::before { content:var(--flip-from,''); position:absolute; inset:0; z-index:2; display:flex; align-items:center; padding:1.5px 0 0 7%; box-sizing:border-box; overflow:hidden; clip-path:inset(0 0 50%); transform-origin:50% 100%; backface-visibility:hidden; background:linear-gradient(180deg,#3b3d36,#292b27 85%); color:#c3c0b2; text-shadow:0 1px 1px #0b0c0a; animation:split-flap-turn ${FLIP_DURATION_MS}ms cubic-bezier(.3,.65,.45,1) both; }
  @keyframes split-flap-turn { to { transform:rotateX(-88deg); opacity:.85; } }
  @keyframes indicator-glow-pulse { 0%,100% { transform:scale(.92); opacity:0; } 50% { transform:scale(1.04); opacity:1; } }
  @media (prefers-reduced-motion:reduce) { .board-indicator::before { animation:none; } .flap-tile.flipping::before { animation-duration:1ms; } }
`;

/** Animate each flap toward its fixed label, with a short stagger down each row. */
export function startSplitFlap(board: HTMLElement): () => void {
  if (board.dataset.animating === 'true') return () => undefined;
  let stopped = false;
  const timers: number[] = [];
  const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  if (reducedMotion) return () => undefined;
  board.dataset.animating = 'true';

  const schedule = (callback: () => void, delay: number) => {
    timers.push(window.setTimeout(() => {
      if (!stopped) callback();
    }, delay));
  };

  board.querySelectorAll<HTMLElement>('.board-row').forEach((row, rowIndex) => {
    row.querySelectorAll<HTMLElement>('.flap-tile').forEach((tile, columnIndex) => {
      const target = tile.dataset.target ?? '';
      const targetIndex = FLAP_CHARACTERS.indexOf(target || ' ');
      const glyph = tile.querySelector<HTMLElement>('.tile-glyph');
      if (targetIndex < 0 || !glyph) return;

      const steps = 5 + Math.floor(Math.random() * 22);
      const startIndex = (targetIndex - steps + FLAP_CHARACTERS.length) % FLAP_CHARACTERS.length;
      const startDelay = rowIndex * SECOND_ROW_DELAY_MS + columnIndex * COLUMN_STAGGER_MS;
      let currentIndex = startIndex;

      const flipNext = (remaining: number) => {
        if (remaining <= 0) return;
        const previous = FLAP_CHARACTERS[currentIndex] ?? ' ';
        currentIndex = (currentIndex + 1) % FLAP_CHARACTERS.length;
        const next = FLAP_CHARACTERS[currentIndex] ?? ' ';
        tile.style.setProperty('--flip-from', JSON.stringify(previous));
        tile.dataset.current = next;
        glyph.textContent = next.trim();
        tile.classList.remove('flipping');
        // Restart the short flap animation for every character in the wheel.
        void tile.offsetWidth;
        tile.classList.add('flipping');
        schedule(() => tile.classList.remove('flipping'), FLIP_DURATION_MS);
        if (remaining > 1) schedule(() => flipNext(remaining - 1), FLIP_DURATION_MS);
      };

      schedule(() => {
        const previous = tile.dataset.current ?? ' ';
        const first = FLAP_CHARACTERS[startIndex] ?? ' ';
        tile.style.setProperty('--flip-from', JSON.stringify(previous));
        tile.dataset.current = first;
        glyph.textContent = first.trim();
        tile.classList.remove('flipping');
        void tile.offsetWidth;
        tile.classList.add('flipping');
        schedule(() => tile.classList.remove('flipping'), FLIP_DURATION_MS);
        schedule(() => flipNext(steps), FLIP_DURATION_MS);
      }, startDelay);
    });
  });

  const longestRun = SECOND_ROW_DELAY_MS + (COLUMN_COUNT - 1) * COLUMN_STAGGER_MS + 27 * FLIP_DURATION_MS + 20;
  schedule(() => { board.dataset.animating = 'false'; }, longestRun);

  return () => {
    stopped = true;
    board.dataset.animating = 'false';
    timers.forEach((timer) => window.clearTimeout(timer));
    board.querySelectorAll('.flap-tile.flipping').forEach((tile) => tile.classList.remove('flipping'));
  };
}
