<script>
  // What is happening in general. Nothing is opened until the person asks for it.
  import { duration, t, tr, when } from './app.svelte.js';
  import Icon from './Icon.svelte';
  let { run, hosts, now, title, stepOf, onopen } = $props();
  const running = $derived(hosts.filter((h) => h.status === 'running'));
  const failed = $derived(hosts.filter((h) => ['failed', 'interrupted', 'reverted'].includes(h.status)));
  const off = $derived(hosts.filter((h) => h.status === 'offline').map((h) => h.name));
  const waiting = $derived(hosts.filter((h) => h.status === 'waiting'));
  const changed = $derived(hosts.filter((h) => h.status === 'changed').length);
  const reboot = $derived(hosts.filter((h) => (h.steps.reboot?.data.reboot_required ?? h.steps.restart?.data.reboot_required ?? h.steps.check_before?.data.reboot_required)).map((h) => h.name));
  const packages = $derived(hosts.filter((h) => h.steps.upgrade?.status === 'changed').reduce((n, h) => n + (h.steps.search?.data.packages?.length ?? 0), 0));
  const pending = $derived(hosts.reduce((n, h) => n + (h.steps.upgrade ? 0 : h.steps.search?.data.packages?.length ?? 0), 0));
  const last = $derived(hosts.flatMap((h) => run.steps.filter((s) => ['ok', 'changed', 'failed', 'interrupted'].includes(h.steps[s].status)).map((s) => ({ h, s, step: h.steps[s], at: h.steps[s].started + h.steps[s].seconds })))
    .sort((a, b) => b.at - a.at).slice(0, 12));
</script>

<section class="det" aria-label={t('overview')}>
  <div class="dh">
    <h2>{t('overview')}</h2>
    <p>{t('finished_n', hosts.length - running.length - waiting.length, hosts.length)}{#if changed}. {t('changed_n', changed)}{/if}{#if packages}. {t('packages_done', packages)}{/if}{#if pending}. {t('packages_found', pending)}{/if}</p>
  </div>
  <div class="body">
    {#if running.length}
      <p class="sub">{t('tab_running')}</p>
      {#each running as h (h.name)}{@const s = stepOf(h)}
        <button class="line" onclick={() => onopen(h)}><span class="state running"><Icon status="running" /></span><b>{h.name}</b><span class="mid">{title(s)}</span><span class="low">{h.steps[s].status === 'running' ? duration(now - h.steps[s].started) : ''}</span></button>
      {/each}
    {/if}
    {#if failed.length}
      <p class="sub">{t('with_failure')}</p>
      {#each failed as h (h.name)}
        <button class="line" onclick={() => onopen(h)}><span class="state failed"><Icon status={h.status} /></span><b>{h.name}</b><span class="mid">{title(stepOf(h))}</span><span></span>{#if h.message}<span class="why">{tr(h.message)}</span>{/if}</button>
      {/each}
    {/if}
    {#if waiting.length}<p class="sub">{t('tab_waiting')}</p><p class="plain mid">{waiting.map((h) => h.name).join(', ')}</p>{/if}
    {#if off.length}<p class="sub">{t('off_group')}</p><p class="plain mid">{off.join(', ')}</p>{/if}
    {#if reboot.length}<p class="sub">{t('needs_reboot')}</p><p class="plain mid">{reboot.join(', ')}</p>{/if}
    {#if last.length}
      <p class="sub">{t('last_steps')}</p>
      {#each last as { h, s, step, at } (h.name + s)}
        <button class="line" onclick={() => onopen(h)}><span class="state {step.status}"><Icon status={step.status} /></span><b>{h.name}</b><span class="mid">{title(s)}</span><span class="low">{when(at)}</span></button>
      {/each}
    {/if}
  </div>
</section>

<style>
  .line{display:grid;grid-template-columns:14px minmax(0,1fr) minmax(0,1.2fr) auto;gap:2px 9px;align-items:center;width:100%;min-height:34px;padding:5px 18px;border-bottom:1px solid var(--line)}
  .line:hover{background:var(--hover)}.line b{font-weight:500;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .line .mid{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .why{grid-column:2/-1;color:var(--bad);overflow-wrap:anywhere}
  .plain{padding:0 18px 10px;overflow-wrap:anywhere}
</style>
