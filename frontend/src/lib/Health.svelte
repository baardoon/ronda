<script>
  // How a host is, apart from its updates.
  import { app, duration, t } from './app.svelte.js';
  let { host } = $props();
  const size = (mb) => (mb >= 1024 ? `${(mb / 1024).toLocaleString(app.language, { maximumFractionDigits: 1 })} GB` : `${mb} MB`);
  const day = (text) => new Date(text + 'T12:00:00').toLocaleDateString(app.language, { day: 'numeric', month: 'short', year: 'numeric' });
  const up = $derived(host.vitals.uptime > 172800 ? t('days_n', Math.floor(host.vitals.uptime / 86400)) : duration(host.vitals.uptime ?? 0));
  const has = (what) => host.health.some((p) => p.what === what);
</script>

{#if host.vitals.disks}
  <p class="sub">{t('condition')}</p>
  <dl>
    {#each host.vitals.disks as d (d.path)}<dt>{t('disk', d.path)}</dt><dd class:error={d.used >= 90}>{t('disk_free', d.used, size(d.free_mb), size(d.total_mb))}</dd>{/each}
    {#if host.vitals.failed.length}<dt>{t('broken_services')}</dt><dd class="error">{host.vitals.failed.join(', ')}</dd>{/if}
    {#if host.support_end}<dt>{t('support')}</dt><dd class:error={has('unsupported') || has('support_ends')}>{t(has('unsupported') ? 'support_over' : 'support_until', day(host.support_end))}</dd>{/if}
    <dt>{t('kernel')}</dt><dd>{host.vitals.kernel}</dd>
    <dt>{t('uptime')}</dt><dd>{up}</dd>
  </dl>
{/if}

<style>
  dl{display:grid;grid-template-columns:minmax(0,auto) minmax(0,1fr);gap:5px 16px;margin:0;padding:2px 18px 14px;border-bottom:1px solid var(--line)}
  dt{color:var(--mid);font-weight:400;overflow-wrap:anywhere}dd{margin:0;text-align:end;overflow-wrap:anywhere}
</style>
