<script>
  import { api, app, duration, refresh, t, when, who } from '../lib/app.svelte.js';
  import Icon from '../lib/Icon.svelte';
  let older = $state([]), end = $state(false), error = $state('');
  refresh().catch((e) => (error = e.text));
  const runs = $derived([...app.runs, ...older.filter((o) => !app.runs.some((r) => r.id === o.id))]);
  async function more() {
    const next = await api('GET', '/runs?before=' + runs.at(-1).started);
    older = [...older, ...next];
    end = next.length < 50;
  }
</script>

<div class="bar"><p><span>{t('runs')}</span></p></div>
<div class="grid">
  {#if error}<p class="none error">{error}</p>{:else if !runs.length}<p class="none">{t('no_runs')}</p>{:else}
    <div class="row cols"><span>{t('runs')}</span><span>{t('result')}</span><span>{t('hosts')}</span><span class="extra">{t('started')}</span><span class="extra">{t('duration')}</span><span class="extra">{t('by')}</span></div>
    {#each runs as run (run.id)}
      <a class="row" href="#/runs/{run.id}">
        <span title={run.playbook?.name}>{run.playbook?.path ?? t('kind_' + run.kind)}</span>
        <span class="state {run.status}"><Icon status={run.status} />{t('run_' + run.status)}</span>
        <span title={run.hosts.join(', ')}>{run.hosts.length === 1 ? run.hosts[0] : app.phone ? t('hosts_n', run.hosts.length) : run.hosts.length}</span>
        <span class="mid extra">{when(run.started)}</span><span class="mid extra">{run.finished ? duration(run.finished - run.started) : ''}</span><span class="mid extra">{who(run.user)}</span>
      </a>
    {/each}
    {#if app.runs.length === 50 && !end}<p class="none"><button class="btn" onclick={more}>{t('more')}</button></p>{/if}
  {/if}
</div>

<style>
  .row{grid-template-columns:1.4fr 1.3fr 1fr 1fr .8fr .7fr}
  :global(.phone) .cols{display:none}
  :global(.phone) a.row{grid-template-columns:minmax(0,1fr) auto;padding-block:9px;gap:2px 10px}
  :global(.phone) a.row>span:first-child{font-weight:500;font-size:16px}
  :global(.phone) a.row>span:nth-child(3){grid-column:1;grid-row:2;color:var(--mid)}
  :global(.phone) a.row>span:nth-child(4){grid-column:2;grid-row:2;text-align:end}
  :global(.phone) a.row>span:nth-child(n+5){display:none}
</style>
