<script>
  import { api, app, duration, refresh, t } from '../lib/app.svelte.js';
  import Bars from '../lib/Bars.svelte';
  import Groups from '../lib/Groups.svelte';
  import { print, save } from '../lib/paper.js';
  const DAY = 86400, spans = { last_week: 7, last_month: 30, last_quarter: 90, last_year: 365 };
  const iso = (d) => [d.getFullYear(), String(d.getMonth() + 1).padStart(2, '0'), String(d.getDate()).padStart(2, '0')].join('-');
  const midnight = (text, more = 0) => { const [y, m, d] = text.split('-').map(Number); return new Date(y, m - 1, d + more).getTime() / 1000; };
  let period = $state('last_month'), of = $state(''), found = $state(null), error = $state(''), busy = $state(false), node = $state(), sort = $state('failed'), asked = 0;
  let from = $state(iso(new Date(Date.now() - 30 * DAY * 1000))), to = $state(iso(new Date()));
  refresh().catch(() => {});

  const all = $derived(app.hosts ?? []);
  const tags = $derived([...new Set(all.flatMap((h) => h.tags))].sort());
  const hosts = $derived(all.filter((h) => !of || (of[0] === '#' ? h.tags.includes(of.slice(1)) : h.name === of)));
  const ids = $derived(of ? hosts.map((h) => h.id).join() || '0' : '');
  const today = iso(new Date());
  // Whole days, today included.
  const range = $derived(spans[period] ? [midnight(today, 1 - spans[period]), midnight(today, 1)] : from && to ? [midnight(from), midnight(to, 1)] : null);
  async function load() {
    if (!range || range[0] >= range[1]) return;
    const mine = ++asked; busy = true;
    try {
      const reply = await api('GET', '/reports?' + new URLSearchParams({ since: range[0], until: range[1], zone: Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC', ...(ids && { hosts: ids }) }));
      if (mine === asked) { found = reply; error = ''; }
    } catch (e) { if (mine === asked) error = e.text; }
    if (mine === asked) busy = false;
  }
  // Again when a run ends.
  $effect(() => { void [range?.join(), ids, app.runs.filter((r) => r.status !== 'running').length && app.runs.map((r) => r.status).join()]; load(); });

  const late = Date.now() / 1000 - 7 * DAY;
  const security = (h) => h.packages?.some((p) => p.security);
  const seen = (h) => (h.checked ?? 0) >= late;
  const bad = (h) => h.status === 'failed';
  const groups = $derived([
    { status: 'ok', label: t('up_to_date'), hosts: hosts.filter((h) => !bad(h) && seen(h) && !h.packages?.length) },
    { status: 'waiting', label: t('with_security'), hosts: hosts.filter((h) => !bad(h) && seen(h) && security(h)) },
    { status: 'waiting', label: t('with_others'), hosts: hosts.filter((h) => !bad(h) && seen(h) && h.packages?.length && !security(h)) },
    { status: 'failed', label: t('s_failed'), hosts: hosts.filter(bad) },
    { status: 'unknown', label: t('not_seen'), hosts: hosts.filter((h) => !bad(h) && !seen(h)) },
    { status: 'interrupted', label: t('needs_reboot'), hosts: hosts.filter((h) => h.reboot) },
  ]);
  const date = (text, options) => new Date(midnight(text) * 1000).toLocaleDateString(app.language, options);
  const label = (b) => found.unit === 'month' ? date(b.start, { month: 'long', year: 'numeric' }) : found.unit === 'week' ? t('week_of', date(b.start, { day: 'numeric', month: 'short' })) : date(b.start, { weekday: 'short', day: 'numeric', month: 'short' });
  const short = (b) => date(b.start, found.unit === 'month' ? { month: 'short' } : { day: 'numeric', month: 'short' });
  const series = (key) => found.bars.map((b) => ({ label: label(b), short: short(b), value: b[key] }));
  const days = (n) => n < 1 ? t('under_a_day') : t(Math.round(n) === 1 ? 'day_n' : 'days_n', Math.round(n));
  const columns = { name: 'host', updated: 'col_updates', failed: 'col_failures', packages: 'col_packages', seconds: 'col_time' };
  const rows = $derived((found?.hosts ?? []).filter((h) => h.updated || h.failed || h.packages).sort((a, b) => sort === 'name' ? a.name.localeCompare(b.name) : (b[sort] ?? -1) - (a[sort] ?? -1) || a.name.localeCompare(b.name)));
  const most = $derived(Math.max(1, ...(found?.packages ?? []).map((p) => p.times)));
  const span = $derived(range ? [range[0], range[1] - 1].map((x) => new Date(x * 1000).toLocaleDateString(app.language, { dateStyle: 'medium' })).join(' – ') : '');
</script>

<div class="bar"><p><span>{t('reports')}</span></p><button class="btn" disabled={!found} onclick={() => print(node)}>{t('print')}</button><button class="btn" disabled={!found} onclick={() => save(node, `${app.project}-${iso(new Date(range[0] * 1000))}-${iso(new Date((range[1] - 1) * 1000))}`)}>{t('download')}</button></div>
<div class="head filters">
  <select bind:value={period} aria-label={t('period')}>{#each [...Object.keys(spans), 'between'] as p}<option value={p}>{t(p)}</option>{/each}</select>
  {#if period === 'between'}<input type="date" bind:value={from} max={to} aria-label={t('from_day')}><input type="date" bind:value={to} min={from} max={today} aria-label={t('to_day')}>{/if}
  <select bind:value={of} aria-label={t('hosts')}><option value="">{t('all_hosts')}</option>
    {#if tags.length}<optgroup label={t('tags')}>{#each tags as x}<option value={'#' + x}>{x}</option>{/each}</optgroup>{/if}
    <optgroup label={t('hosts')}>{#each all as h}<option>{h.name}</option>{/each}</optgroup></select>
</div>
{#if error}<p class="none error" role="alert">{error}</p>{/if}
{#if found}
  <div class="grid" class:old={busy} bind:this={node}>
    <div class="dh onpaper"><h1>{t('reports')}</h1><p>{span}. {of ? of.replace('#', '') : t('all_hosts')}</p></div>
    <div class="halves">
      <section>
        <div class="group">{t('now')}</div>
        <Groups {groups} href={(h) => '#/hosts/' + h.id} />
      </section>
      <section>
        <div class="group">{t('exposure')}<span>{t('exposure_hint')}</span></div>
        {#if found.exposure.installed}
          <dl><dt>{t('exp_median')}</dt><dd>{days(found.exposure.median)}</dd><dt>{t('exp_most')}</dt><dd>{days(found.exposure.most)}</dd><dt>{t('exp_installed')}</dt><dd>{found.exposure.installed}</dd></dl>
        {:else}<p class="plain mid">{t(found.exposure.since ? 'exp_none' : 'exp_never')}</p>{/if}
        {#if found.exposure.waiting}
          <p class="sub">{t('exp_waiting', found.exposure.waiting)}</p>
          {#each found.exposure.oldest as x (x.host + x.name)}<div class="line three"><a href="#/hosts/{x.host_id}">{x.host}</a><span class="mid">{x.name}</span><span>{days(x.days)}</span></div>{/each}
        {/if}
      </section>
    </div>
    <div class="group">{span}<span>{t('period_hint')}</span></div>
    <div class="facts"><span><strong>{found.totals.runs}</strong> {t('tot_runs')}</span><span><strong>{found.totals.updated}</strong> {t('tot_updated')}</span><span><strong>{found.totals.packages}</strong> {t('tot_packages')}</span><span><strong>{found.totals.security}</strong> {t('tot_security')}</span><span><strong>{found.totals.failed}</strong> {t('tot_failed')}</span></div>
    {#if found.totals.runs}
      <div class="halves"><Bars title={t('chart_updated')} points={series('updated')} /><Bars title={t('chart_failed')} points={series('failed')} tone="bad" /></div>
      <details class="numbers"><summary>{t('as_table')}</summary><table><thead><tr><th>{t(found.unit === 'day' ? 'day' : found.unit)}</th><th>{t('col_updates')}</th><th>{t('col_failures')}</th></tr></thead>
        <tbody>{#each found.bars as b (b.start)}<tr><td>{label(b)}</td><td>{b.updated}</td><td>{b.failed}</td></tr>{/each}</tbody></table></details>
      <div class="group">{t('per_host')}</div>
      <div class="scroll"><table><thead><tr>{#each Object.entries(columns) as [key, text]}<th aria-sort={sort === key ? (key === 'name' ? 'ascending' : 'descending') : undefined}><button onclick={() => (sort = key)}>{t(text)}</button></th>{/each}</tr></thead>
        <tbody>{#each rows as h (h.id)}<tr><td><a href="#/hosts/{h.id}">{h.name}</a></td><td>{h.updated}</td><td class:some={h.failed}>{h.failed}</td><td>{h.packages}</td><td>{h.seconds ? duration(h.seconds) : '—'}</td></tr>{/each}</tbody></table></div>
      {#if found.packages.length}
        <div class="group">{t('per_package')}<span>{t('per_package_hint')}</span></div>
        {#each found.packages as p (p.name)}<div class="line often"><span>{p.name}{#if p.security}<span class="low">, {t('security').toLowerCase()}</span>{/if}</span><span class="track"><span style:width="{(100 * p.times) / most}%"></span></span><span>{p.times}</span><span class="mid">{t(p.hosts === 1 ? 'host_one' : 'hosts_n', p.hosts)}</span></div>{/each}
      {/if}
    {:else}<p class="none">{t('nothing_done')}</p>{/if}
  </div>
{:else if !error}<p class="none">{t('loading')}</p>{/if}

<style>
  .filters{display:flex;flex-wrap:wrap;gap:8px;padding:10px 18px}.filters select,.filters input{width:auto;height:28px;max-width:100%}
  .old{opacity:.55}
  .halves{display:grid;grid-template-columns:repeat(2,minmax(0,1fr))}.halves section+section{border-inline-start:1px solid var(--line)}
  .facts{padding:12px 18px}
  .plain{padding:12px 18px;font-weight:400}
  dl{display:grid;grid-template-columns:minmax(0,1fr) auto;margin:0;padding:4px 0}dt,dd{margin:0;padding:5px 18px}dt{color:var(--mid)}dd{text-align:end;font-weight:500}
  .line{display:grid;gap:10px;align-items:center;min-height:34px;padding:4px 18px;border-bottom:1px solid var(--line)}.line>*{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .three{grid-template-columns:minmax(0,1fr) minmax(0,1.3fr) auto}.often{grid-template-columns:minmax(0,1.2fr) minmax(0,2fr) 34px 80px}.often>span:nth-child(3){text-align:end}
  .track{height:8px}.track span{display:block;height:100%;border-radius:0 4px 4px 0;background:var(--low)}
  a:hover{text-decoration:underline}
  table{width:100%;border-collapse:collapse}th,td{padding:7px 18px;text-align:end;font-weight:400;border-bottom:1px solid var(--line);white-space:nowrap}th:first-child,td:first-child{text-align:start}
  th{color:var(--low)}th button:hover{color:var(--ink)}th[aria-sort] button{color:var(--ink);font-weight:500}.some{color:var(--bad)}
  .scroll{overflow-x:auto}.numbers{border-bottom:1px solid var(--line)}.numbers summary{padding:6px 18px 12px;margin:0!important}
  .onpaper{border-bottom:1px solid var(--line)}
  :global(.touch) .filters :is(select,input){height:42px}
  :global(.phone) .halves{grid-template-columns:minmax(0,1fr)}:global(.phone) .halves section+section{border:0}
  :global(.phone) .often{grid-template-columns:minmax(0,1.4fr) minmax(0,1fr) 30px}:global(.phone) .often>span:last-child{display:none}
  :global(.phone) :is(th,td){padding-inline:10px}:global(.phone) :is(th,td):first-child{padding-inline-start:18px}
</style>
