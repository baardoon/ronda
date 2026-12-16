<script>
  // Phones have it below, where the thumb is; tablets, on a side.
  import { app, can, t } from './app.svelte.js';
  import Logo from './Logo.svelte';
  let { page, pending, running, urgent } = $props();
  const items = $derived([
    ['hosts', 'M3 5h18v6H3zM3 13h18v6H3zM7 8h.01M7 16h.01', pending],
    ['runs', 'M8 5v14l11-7z', running],
    ['schedules', 'M12 7v5l3 2M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z', 0],
    ['playbooks', 'M6 3h9l4 4v14H6zM14 3v5h5M9 13h6M9 17h6', 0],
    ...(app.phone ? [] : [
      ['vulnerabilities', 'M12 3l7 3v5c0 5-3 8-7 10-4-2-7-5-7-10V6zM12 8v4M12 15h.01', urgent],
      ['reports', 'M4 20h16M7 16v-5M12 16V5M17 16V9', 0],
      ['snapshots', 'M4 7h3l2-2h6l2 2h3v12H4zM12 16a3 3 0 1 0 0-6 3 3 0 0 0 0 6z', 0],
      ['policies', 'M4 7h9M17 7h3M4 17h3M11 17h9M15 5v4M9 15v4', 0],
      ['integrations', 'M9 4v5M15 4v5M6 9h12v3a6 6 0 0 1-12 0zM12 18v3', 0],
      ['keys', 'M8 16a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM12 12h9v3M17 12v3', 0],
      ['settings', 'M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM12 3v3M12 18v3M3 12h3M18 12h3M5.600 5.600l2.100 2.100M16.300 16.300l2.100 2.100M5.600 18.400l2.100-2.100M16.300 7.700l2.100-2.100', app.newer ? 1 : 0],
    ]),
    ['more', 'M5 12h.01M12 12h.01M19 12h.01', app.phone ? urgent || (app.newer ? 1 : 0) : 0],
  ].filter(([name]) => can('admin') || !['integrations', 'keys'].includes(name) && (name !== 'playbooks' || can('operator'))));
  const at = $derived(items.some(([name]) => name === page) ? page : 'more');
</script>

<nav class="touchnav" aria-label={t('menu')}>
  {#if !app.phone}<span class="brand"><Logo size={58} busy={running > 0} /></span>{/if}
  {#each items as [name, shape, count]}
    <a href="#/{name}" aria-current={at === name ? 'page' : undefined}>
      <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width={name === 'more' ? 2.6 : 1.7} stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d={shape} /></svg>
      <span>{t({ more: 'menu', schedules: 'schedules_short', integrations: 'integrations_short', keys: 'keys_short', vulnerabilities: 'vulnerabilities_short' }[name] ?? name)}</span>{#if count}<i class:alert={['more', 'settings', 'vulnerabilities'].includes(name)}>{count}</i>{/if}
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
  :global(.touch:not(.phone)) .touchnav{flex-direction:column;width:96px;gap:2px;padding:env(safe-area-inset-top) 8px 8px max(8px,env(safe-area-inset-left));overflow:auto}
  :global(.touch:not(.phone)) a{flex:none;min-height:54px;border-radius:8px}
  :global(.touch:not(.phone)) a[aria-current]{background:var(--sel)}
  @media(max-height:700px){:global(.touch:not(.phone)) a{min-height:42px}:global(.touch:not(.phone)) a svg{width:20px;height:20px}:global(.touch:not(.phone)) .brand{padding:6px 0 8px}}
</style>
