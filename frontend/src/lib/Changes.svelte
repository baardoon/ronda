<script>
  // What is pending on a host, and what changes in each package.
  import { api, t } from './app.svelte.js';
  import Cve from './Cve.svelte';
  import Packages from './Packages.svelte';
  let { host } = $props();
  let found = $state(null);
  $effect(() => { void [host.checked, host.updated, JSON.stringify(host.risk)]; api('GET', `/hosts/${host.id}/changes`).then((r) => (found = r), () => {}); });
  const grave = (p) => p.cves.filter((c) => c.exploited || c.level === 'critical').length;
</script>

{#if !found}<Packages packages={host.packages} />
{:else}
  {#each found as p (p.name + p.candidate)}
    {#if p.text || p.cves.length}
      <details><summary><span>{p.name}</span><i class:error={grave(p)}>{p.cves.length ? t('cves_n', p.cves.length) : p.security ? t('security') : ''}</i><code>{p.current && p.current + ' → '}{p.candidate}</code></summary>
        <div class="in">
          {#each p.cves as c (c.id)}<Cve cve={c} />{/each}
          {#if p.text}<pre>{p.text}</pre>{:else}<p class="low">{t('no_changelog')}</p>{/if}
        </div></details>
    {:else}<Packages packages={[p]} />{/if}
  {/each}
{/if}

<style>
  details{border-bottom:1px solid var(--line)}
  summary{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:1px 10px;padding:8px 18px;margin:0!important;color:inherit;list-style:none}
  summary:hover{background:var(--hover)}summary i{font-style:normal;color:var(--mid)}summary i.error{color:var(--bad)}
  summary code{grid-column:1/-1;color:var(--low);overflow-wrap:anywhere}
  .in{gap:10px;padding:4px 18px 14px}pre{padding:8px 0 0;border-top:1px solid var(--line);max-height:340px;overflow:auto}
</style>
