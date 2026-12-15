<script>
  // Six hosts around an R; the green one is the one being visited. Small, only three fit.
  let { size = 20, busy = false } = $props();
  const small = $derived(size <= 24);
</script>

<svg width={size} height={size} viewBox="0 0 64 64" fill="none" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
  <rect width="64" height="64" rx="15" fill="var(--ink)" />
  {#if small}
    <path d="M-8 12V-12H1.5a7.2 7.2 0 0 1 0 14.4H-8M1 2.4 9 12" stroke="var(--bg)" stroke-width="6.4" transform="translate(32.3 32)" />
    <g class:busy stroke-width="5.4"><path d="M52.48 46.34A25 25 0 0 1 21.43 54.66M9.34 42.57A25 25 0 0 1 17.66 11.52" stroke="var(--bg)" /><path d="M34.18 7.10A25 25 0 0 1 56.90 29.82" stroke="#4cb782" /></g>
  {:else}
    <path d="M-8 12V-3M-8-12H1.5a7.2 7.2 0 0 1 0 14.4H-1.5L8.5 12" stroke="var(--bg)" stroke-width="5.2" transform="translate(32.3 32)" />
    <g class="six" class:busy stroke-width="4.4"><path d="M56.47 30.72A24.5 24.5 0 0 1 52.55 45.34M45.34 52.55A24.5 24.5 0 0 1 30.72 56.47M20.88 53.83A24.5 24.5 0 0 1 10.17 43.12M7.53 33.28A24.5 24.5 0 0 1 11.45 18.66M18.66 11.45A24.5 24.5 0 0 1 33.28 7.53" stroke="var(--bg)" /><path d="M43.12 10.17A24.5 24.5 0 0 1 53.83 20.88" stroke="#4cb782" /></g>
  {/if}
</svg>

<style>
  g{transform-origin:32px 32px}
  .busy{animation:round 3s steps(3) infinite}.busy.six{animation:round 6s steps(6) infinite}
  @keyframes round{to{transform:rotate(360deg)}}
  @media(prefers-reduced-motion:reduce){.busy{animation:none}}
</style>
