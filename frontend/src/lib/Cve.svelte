<script>
  import { app, t } from './app.svelte.js';
  let { cve } = $props();
  const percent = (n) => (n < .001 ? '<' : '') + Math.max(.1, n * 100).toLocaleString(app.language, { maximumFractionDigits: n < .1 ? 1 : 0 });
</script>

<div class="cve">
  <p><b>{cve.id}</b><span class:error={cve.level === 'critical'}>{t('level_' + cve.level)}{#if cve.score != null}{' '}{cve.score.toLocaleString(app.language, { minimumFractionDigits: 1 })}{/if}</span>
    {#if cve.exploited}<span class="error">{t('exploited')}</span>{/if}
    {#if cve.epss != null}<span class="low">{t('epss', percent(cve.epss))}</span>{/if}</p>
  {#if cve.summary}<p class="says" lang="en">{cve.summary}</p>{/if}
</div>

<style>
  p{display:flex;flex-wrap:wrap;gap:2px 12px}b{font-weight:600}.says{color:var(--mid);font-weight:400;overflow-wrap:anywhere}
</style>
