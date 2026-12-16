<script>
  // Phones have it below, where the thumb is; tablets, on a side.
  import { app, t } from './app.svelte.js';
  import Logo from './Logo.svelte';
  let { page, pending, running } = $props();
  const items = $derived([
    ['hosts', 'M3 5h18v6H3zM3 13h18v6H3zM7 8h.01M7 16h.01', pending],
    ['runs', 'M8 5v14l11-7z', running],
    ['schedules', 'M12 7v5l3 2M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z', 0],
    ['playbooks', 'M6 3h9l4 4v14H6zM14 3v5h5M9 13h6M9 17h6', 0],
    ['more', 'M5 12h.01M12 12h.01M19 12h.01', app.newer ? 1 : 0],
  ]);
  const at = $derived(items.some(([name]) => name === page) ? page : 'more');
</script>

<nav class="touchnav" aria-label={t('menu')}>
  {#if !app.phone}<span class="brand"><Logo size={58} busy={running > 0} /></span>{/if}
  {#each items as [name, shape, count]}
    <a href="#/{name}" aria-current={at === name ? 'page' : undefined}>
      <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width={name === 'more' ? 2.6 : 1.7} stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d={shape} /></svg>
      <span>{t({ more: 'menu', schedules: 'schedules_short' }[name] ?? name)}</span>{#if count}<i class:alert={name === 'more'}>{count}</i>{/if}
    </a>
  {/each}
</nav>

<style>
  .touchnav{display:flex;background:var(--side)}
  .brand{display:grid;place-items:center;padding:14px 0 18px}
  a{position:relative;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:3px;min-height:56px;color:var(--low);font-size:12px;flex:1}
  a span{max-width:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;padding:0 2px}
  a[aria-current]{color:var(--ink);font-weight:600}
  i{position:absolute;top:5px;left:calc(50% + 7px);min-width:18px;padding:0 5px;border-radius:9px;background:var(--ink);color:var(--bg);font:600 11px/18px "Inter Variable",sans-serif;text-align:center}
  .alert{background:var(--bad)}
  :global(.phone) .touchnav{order:2;border-top:1px solid var(--line);padding:0 4px env(safe-area-inset-bottom)}
  :global(.touch:not(.phone)) .touchnav{flex-direction:column;width:92px;gap:6px;padding:env(safe-area-inset-top) 6px 8px env(safe-area-inset-left);overflow:auto}
  :global(.touch:not(.phone)) a{flex:none;min-height:60px;border-radius:8px}
  :global(.touch:not(.phone)) a[aria-current]{background:var(--sel)}
</style>
