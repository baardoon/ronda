<script>
  // What has been done to one host, the newest first.
  import { api, t, tr, when } from './app.svelte.js';
  import Icon from './Icon.svelte';
  import Packages from './Packages.svelte';
  let { host } = $props();
  let rows = $state([]), shown = $state(6), end = $state(false);
  // Again, when a run has changed something.
  $effect(() => { void [host.busy, host.checked, host.updated, host.status]; api('GET', `/hosts/${host.id}/history`).then((r) => { rows = r; end = r.length < 20; }, () => {}); });
  async function more() {
    if (shown < rows.length) shown += 20;
    else { const next = await api('GET', `/hosts/${host.id}/history?before=${rows.at(-1).time}`); rows = [...rows, ...next]; end = next.length < 20; shown += 20; }
  }
</script>

{#if rows.length}
  <p class="sub">{t('history')}</p>
  {#each rows.slice(0, shown) as r (r.run_id)}
    <details><summary><span class="state {r.status}"><Icon status={r.status} /></span><span class="what">{t('kind_' + r.kind)}{#if r.packages.length}<span class="low">, {t('packages_n', r.packages.length)}</span>{/if}</span><span class="low">{when(r.time)}</span></summary>
      <p class="mid">{#if r.message}{tr(r.message)} {/if}<a href="#/runs/{r.run_id}">{t('see_run')}</a></p>
      {#if r.packages.length}<Packages packages={r.packages} />{/if}</details>
  {/each}
  {#if shown < rows.length || !end}<p class="pad"><button class="btn" onclick={more}>{t('more')}</button></p>{/if}
{/if}

<style>
  details{border-bottom:1px solid var(--line)}
  summary{display:grid;grid-template-columns:14px minmax(0,1fr) auto;gap:9px;align-items:center;min-height:34px;padding:4px 18px;margin:0!important;color:inherit;list-style:none}
  summary:hover{background:var(--hover)}.what{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  details>p{padding:2px 18px 10px;overflow-wrap:anywhere}a{text-decoration:underline}.pad{padding:12px 18px}
</style>
