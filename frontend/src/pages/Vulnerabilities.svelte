<script>
  // Every one that some host can already fix, the most urgent first.
  import { can, api, app, confirmRun, refresh, t, when } from '../lib/app.svelte.js';
  import Cve from '../lib/Cve.svelte';
  let data = $state(null), error = $state(''), busy = $state(false), state = $state('f_all'), text = $state(''), most = $state(100);
  const load = async () => { try { data = await api('GET', '/vulnerabilities'); } catch (e) { error = e.text; } };
  // Again when a run ends, as it may have fixed some.
  $effect(() => { void app.runs.filter((r) => r.status === 'running').length; load(); });
  const filters = { f_all: () => true, f_exploited: (i) => i.exploited, f_critical: (i) => i.level === 'critical', f_high: (i) => i.level === 'high' };
  const words = $derived(text.toLowerCase().split(/\s+/).filter(Boolean));
  const within = $derived((data?.items ?? []).filter((i) => words.every((w) => [i.id, i.summary, ...i.packages, ...i.hosts.map((h) => h.name)].some((x) => x.toLowerCase().includes(w)))));
  const shown = $derived(within.filter(filters[state]));
  const able = $derived((app.hosts ?? []).filter((h) => !h.busy && !h.is_self && shown.some((i) => i.hosts.some((x) => x.id === h.id))));
  async function look() {
    busy = true; error = '';
    try { data = await api('POST', '/vulnerabilities/check'); await refresh(); } catch (e) { error = e.text; }
    busy = false;
  }
</script>

<div class="bar"><p><span>{t('vulnerabilities')}</span></p>
  {#if can('operator')}<button class="btn" disabled={!able.length} onclick={() => confirmRun('update', able)}>{t('update_these', able.length)}</button>{/if}</div>
{#if data}
  <div class="head">
    <div class="tabs">{#each Object.keys(filters) as key}<button aria-pressed={state === key} onclick={() => (state = key)}>{t(key)}<span>{within.filter(filters[key]).length}</span></button>{/each}</div>
    <div class="tools"><input type="search" bind:value={text} placeholder={t('filter_cves')} aria-label={t('filter_cves')} autocomplete="off" spellcheck="false">
      <span class="low">{t('severity_seen', when(data.checked))} {#if can('operator')}<button class="link" disabled={busy || data.working} onclick={look}>{busy || data.working ? t('rating') : t('look_severity')}</button>{/if}</span></div>
    {#if data.error}<p class="error">{t('severity_error', data.error)}</p>{/if}
  </div>
{/if}
<div class="grid">
  {#if error}<p class="none error" role="alert">{error}</p>{/if}
  {#if data && !data.items.length}<p class="none">{t('no_cves')}</p>
  {:else if data && !shown.length}<p class="none">{t('none_filtered')}</p>{/if}
  {#each shown.slice(0, most) as i (i.id)}
    <div class="one"><Cve cve={i} />
      <p class="where"><span class="mid">{i.packages.slice(0, 6).join(', ')}{i.packages.length > 6 ? ` +${i.packages.length - 6}` : ''}</span>
        {#each i.hosts.slice(0, 12) as h (h.id)}<a href="#/hosts/{h.id}">{h.name}</a>{/each}{#if i.hosts.length > 12}<span class="low">+{i.hosts.length - 12}</span>{/if}</p></div>
  {/each}
  {#if shown.length > most}<p class="none"><button class="btn" onclick={() => (most += 200)}>{t('more')}</button></p>{/if}
  {#if data}
    <div class="foot">
      {#if data.unread.length}<p>{t('cves_unread', data.unread.join(', '))}</p>{/if}
      <p>{t('cves_about')}</p>
      {#if can('admin')}<label class="check"><input type="checkbox" checked={data.check} onchange={async (e) => { try { await api('PUT', '/vulnerabilities', { check: e.target.checked }); await load(); } catch (x) { error = x.text; } }}>{t('cves_check')}</label>{/if}
    </div>
  {/if}
</div>

<style>
  .head{padding-top:10px}.head .error{padding-bottom:10px}
  .tools{display:flex;flex-wrap:wrap;gap:8px 14px;align-items:center;padding-bottom:10px}.tools input{width:280px;height:28px}
  .link{text-decoration:underline;margin-inline-start:6px}
  .one{display:grid;grid-template-columns:minmax(0,1.7fr) minmax(0,1fr);gap:4px 24px;padding:11px 18px;border-bottom:1px solid var(--line)}
  .where{display:flex;flex-wrap:wrap;gap:2px 10px;align-content:flex-start;font-weight:400}.where .mid{flex-basis:100%;overflow-wrap:anywhere}.where a{text-decoration:underline}
  .foot{display:grid;gap:10px;padding:20px 18px 30px;color:var(--mid);max-width:760px}.foot p{font-weight:400}
  :global(.touch) .tools input{height:42px}:global(.touch) .where a{padding:6px 0}
  :global(.phone) .tools input{width:100%}:global(.phone) .one{grid-template-columns:minmax(0,1fr)}
</style>
