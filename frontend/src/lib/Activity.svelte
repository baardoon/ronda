<script>
  // In the menu: only what is in progress, and what failed and nobody has opened yet.
  import { app, t, when } from './app.svelte.js';
  import Icon from './Icon.svelte';
  const live = $derived(app.runs.filter((r) => r.status === 'running'));
  const bad = $derived(app.runs.filter((r) => !r.seen && ['failed', 'halted', 'interrupted'].includes(r.status)).slice(0, 3));
  const name = (r) => r.playbook?.path ?? t('kind_' + r.kind);
</script>

{#if live.length || bad.length}
  <div class="activity">
    {#each live as r (r.id)}
      <a href="#/runs/{r.id}"><span class="state running"><Icon status="running" /></span><span class="what">{name(r)}</span><i>{t('n_of', r.done, r.hosts.length)}</i>
        <span class="line"><span style:width="{(100 * r.done) / r.hosts.length}%"></span></span></a>
    {/each}
    {#each bad as r (r.id)}
      <a href="#/runs/{r.id}"><span class="state failed"><Icon status={r.status} /></span><span class="what">{name(r)}</span><i>{when(r.started).split(',')[0]}</i></a>
    {/each}
  </div>
{/if}

<style>
  .activity{display:grid;gap:1px;margin-top:20px;padding-top:12px;border-top:1px solid var(--line)}
  .activity a{display:grid;grid-template-columns:14px minmax(0,1fr) auto;gap:4px 8px;align-items:center}
  .what{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .line{grid-column:1/-1;height:3px;border-radius:2px;background:var(--sel);overflow:hidden}
  .line span{display:block;height:100%;background:var(--run);transition:width .4s}
</style>
