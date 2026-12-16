<script>
  import { app, can, go, start, t } from './app.svelte.js';
  let { onclose } = $props();
  let query = $state(''), at = $state(0), error = $state('');
  const open = (node) => node.showModal();
  const idle = $derived((app.hosts ?? []).filter((h) => !h.busy).map((h) => h.id));
  const items = $derived([
    ...(app.hosts ?? []).map((h) => [h.name, h.address, () => go('/hosts/' + h.id)]),
    ...(can('admin') ? [[t('add_host'), t('action'), () => go('/hosts/new')], [t('import_hosts'), t('action'), () => go('/hosts/import')], [t('keys'), t('action'), () => go('/keys')], [t('integrations'), t('action'), () => go('/integrations')]] : []),
    ...(can('operator') ? [[t('playbooks'), t('action'), () => go('/playbooks')]] : []),
    ...(can('operator') && idle.length ? [[t('search_updates'), t('action'), () => start('search', idle)]] : []),
    [t('vulnerabilities'), t('action'), () => go('/vulnerabilities')],
    [t('runs'), t('action'), () => go('/runs')],
    [t('reports'), t('action'), () => go('/reports')], [t('snapshots'), t('action'), () => go('/snapshots')], [t('schedules'), t('action'), () => go('/schedules')], [t('policies'), t('action'), () => go('/policies')],
    ...(can('admin') ? ['general', 'notices', 'security', 'access', 'system', 'activity'] : ['general', 'security']).map((x) => [`${t('settings')}: ${t('set_' + x)}`, t('action'), () => go('/settings/' + x)]),
  ].filter((i) => i[0].toLowerCase().includes(query.trim().toLowerCase())));

  async function choose(item) {
    if (!item) return;
    try { await item[2](); onclose(); } catch (e) { error = e.text; }
  }
  function keys(e) {
    if (e.key === 'Enter') { e.preventDefault(); choose(items[at]); }
    const step = { ArrowDown: 1, ArrowUp: -1 }[e.key];
    if (step && items.length) { e.preventDefault(); at = (at + step + items.length) % items.length; }
  }
</script>

<dialog {@attach open} {onclose} aria-label={t('find')} onclick={(e) => e.target === e.currentTarget && onclose()}>
  <input bind:value={query} oninput={() => (at = 0)} onkeydown={keys} placeholder={t('palette')} aria-label={t('palette')} autocomplete="off">
  <div class="list">
    {#each items as item, i}
      <button class:on={i === at} onclick={() => choose(item)}>{item[0]}<span>{item[1]}</span></button>
    {:else}<p class="sub">{t('no_results')}</p>{/each}
    {#if error}<p class="sub error" role="alert">{error}</p>{/if}
  </div>
</dialog>

<style>
  dialog input{height:50px!important;padding:0 16px!important;border:0!important;border-bottom:1px solid var(--line)!important;border-radius:0!important;background:none!important;font-size:16px;outline:0}
  .list{max-height:310px;overflow:auto;padding:6px}
  .list button{display:flex;justify-content:space-between;width:100%;padding:9px 10px;border-radius:6px}
  .list button.on,.list button:hover{background:var(--sel)}
  .list span{color:var(--low)}
</style>
