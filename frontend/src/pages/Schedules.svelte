<script>
  import { can, api, app, clockTime, go, refresh, t, when, tr } from '../lib/app.svelte.js';
  import Dialog from '../lib/Dialog.svelte';
  import Time from '../lib/Time.svelte';
  let repositories = $state([]);
  if (can('operator')) api('GET', '/repositories').then((r) => (repositories = r), () => {});
  let schedules = $state(null), form = $state(null), deleting = $state(null), error = $state('');
  const load = async () => { try { schedules = await api('GET', '/schedules'); } catch (e) { error = e.text; } };
  load();
  const here = Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC';
  const zones = $derived([...new Set([here, form?.timezone ?? here, 'UTC', ...(Intl.supportedValuesOf?.('timeZone') ?? [])])]);
  const tags = $derived([...new Set((app.hosts ?? []).flatMap((h) => h.tags))].sort());
  const hosts = $derived((app.hosts ?? []).filter((h) => !h.is_self || ['search', 'report'].includes(form?.kind)));
  // 1 January 2024 was a Monday, which is day 0.
  const day = (d, weekday = 'short') => new Date(Date.UTC(2024, 0, 1 + d)).toLocaleDateString(app.language, { weekday, timeZone: 'UTC' });
  const fields = ({ name, enabled, kind, days, time, timezone, target, tag, hosts, repository_id, playbook, snapshot, weeks, until, without, parallel, max_failures, waves }) => ({ name, enabled, kind, days, time, timezone, target, tag, hosts, repository_id, playbook, snapshot, weeks, until, without, parallel, max_failures, waves });
  const edit = (s) => { error = ''; form = s ? { id: s.id, ...fields($state.snapshot(s)) }
    : { name: '', enabled: true, kind: 'search', days: [0, 1, 2, 3, 4, 5, 6], time: '04:00', timezone: here, target: 'all', tag: tags[0] ?? '', hosts: [], repository_id: null, playbook: '', snapshot: true, weeks: [], until: '', without: '', parallel: null, max_failures: null, waves: [] }; };
  const touches = (kind) => kind === 'update' || kind === 'reboot';
  const span = (hours) => (!hours ? t('wait_none') : hours < 48 || hours % 24 ? t('wait_hours', hours) : t('wait_days', hours / 24));
  const waits = [0, 1, 2, 4, 8, 12, 24, 48, 72, 168];
  let leaving = $state(null);
  async function waves(s, action) { error = ''; try { const { run } = await api('POST', `/schedules/${s.id}/waves`, { action }); await refresh(); if (run) go('/runs/' + run); else await load(); } catch (e) { error = e.text; } }
  const weeks = (s) => (s.weeks.length ? ` (${s.weeks.map((w) => t('week_' + w)).join(', ')})` : '');
  const times = (s) => `${s.days.length === 7 ? t('every_day') : s.days.map((d) => day(d)).join(', ')}${weeks(s)}, ${clockTime(s.time)}${s.until && ' - ' + clockTime(s.until)}${s.timezone === here ? '' : ` (${s.timezone})`}`;
  const result = (s) => s.result.startsWith('busy: ') ? t('r_some_busy', s.result.slice(6)) : ['missed', 'busy', 'no_hosts', 'error', 'reported', 'no_channels', 'waves', 'wave_failed', 'outside'].includes(s.result) ? t('r_' + s.result) : tr(s.result);
  async function now(s) {
    error = '';
    try { const { run } = await api('POST', `/schedules/${s.id}/run`); await refresh(); if (run) go('/runs/' + run); else await load(); } catch (e) { error = e.text; }
  }
  let starting = $state(null);
  async function send(id, body) {
    error = '';
    try { await (id ? api('PUT', '/schedules/' + id, body) : api('POST', '/schedules', body)); form = null; await load(); } catch (e) { error = e.text; }
  }
</script>

<div class="bar"><p><span>{t('schedules')}</span></p>{#if can('admin')}<button class="btn" onclick={() => (form ? (form = null) : edit())}>{form ? t('cancel') : t('add_schedule')}</button>{/if}</div>
<div class="grid">
  {#if form}
    <form class="form pad" onsubmit={(e) => { e.preventDefault(); send(form.id, fields($state.snapshot(form))); }}>
      <label><span>{t('name')}</span><input bind:value={form.name} required maxlength="64" autocomplete="off"></label>
      <label><span>{t('what_runs')}</span><select bind:value={form.kind}><option value="search">{t('kind_search')}</option><option value="update">{t('kind_update')}</option><option value="reboot">{t('kind_reboot')}</option><option value="report">{t('kind_report')}</option>{#if repositories.some((r) => r.playbooks.length)}<option value="playbook">{t('kind_playbook')}</option>{/if}</select></label>
      {#if form.kind === 'playbook'}
        <label><span>{t('choose_playbook')}</span><select required value={form.playbook && `${form.repository_id}:${form.playbook}`} onchange={(e) => { const [id, ...path] = e.target.value.split(':'); form.repository_id = +id; form.playbook = path.join(':'); }}><option value=""></option>{#each repositories as r (r.id)}{#each r.playbooks as path}<option value={`${r.id}:${path}`}>{r.name}: {path}</option>{/each}{/each}</select><span class="hint">{t('approved_then')}</span></label>
        <label class="check"><input type="checkbox" bind:checked={form.snapshot}>{t('snapshot_first')}</label>
      {/if}
      {#if form.kind === 'update'}<p class="hint">{t('update_alone')}</p>{:else if form.kind === 'report'}<p class="hint">{t('report_hint')}</p>{/if}
      <fieldset><legend>{t('days')}</legend>{#each [0, 1, 2, 3, 4, 5, 6] as d}<label class="check" title={day(d, 'long')}><input type="checkbox" value={d} bind:group={form.days}>{day(d)}</label>{/each}</fieldset>
      <div class="field"><span>{t('time')}</span><Time bind:value={form.time} /></div>
      <label><span>{t('timezone')}</span><select bind:value={form.timezone}>{#each zones as z}<option>{z}</option>{/each}</select></label>
      <label><span>{t('which_hosts')}</span><select bind:value={form.target}>{#each ['all', 'tag', 'hosts'] as x}<option value={x}>{t('target_' + x)}</option>{/each}</select></label>
      {#if form.target === 'tag'}
        <label><span>{t('tag')}</span><input bind:value={form.tag} required maxlength="32" list="tags" autocomplete="off"><datalist id="tags">{#each tags as x}<option value={x}></option>{/each}</datalist></label>
      {:else if form.target === 'hosts'}
        <fieldset>{#each hosts as h (h.id)}<label class="check"><input type="checkbox" value={h.id} bind:group={form.hosts}>{h.name}</label>{/each}</fieldset>
      {/if}
      {#if touches(form.kind)}
        <label class="check"><input type="checkbox" checked={form.waves.length > 0} onchange={(e) => (form.waves = e.target.checked ? [{ tag: '', wait: 24 }] : [])}>{t('in_waves')}</label>
        {#if form.waves.length}
          <div class="waves"><p class="hint">{t('waves_hint')}</p>
            {#each form.waves as wave, i}
              <div class="wave"><label><span>{t(i ? 'wave_then' : 'wave_first')}</span><input bind:value={wave.tag} required maxlength="32" list="wave-tags" autocomplete="off" placeholder={t('tag')}></label>
                <label><span>{t('wave_wait')}</span><select bind:value={wave.wait}>{#each [...new Set([...waits, wave.wait])].sort((a, b) => a - b) as w}<option value={w}>{span(w)}</option>{/each}</select></label>
                <button type="button" class="btn" onclick={() => form.waves.splice(i, 1)}>{t('remove')}</button></div>
            {/each}
            <datalist id="wave-tags">{#each tags as x}<option value={x}></option>{/each}</datalist>
            <p>{t('wave_rest')}</p>
            {#if form.waves.length < 5}<div class="buttons"><button type="button" class="btn" onclick={() => form.waves.push({ tag: '', wait: 24 })}>{t('add_wave')}</button></div>{/if}</div>
        {/if}
      {/if}
      <details open={!!(form.weeks.length || form.until || form.without || form.parallel || form.max_failures != null)}><summary>{t('more_options')}</summary><div>
        <fieldset><legend>{t('weeks')}</legend>{#each [1, 2, 3, 4, 5] as w}<label class="check"><input type="checkbox" value={w} bind:group={form.weeks}>{t('week_' + w)}</label>{/each}<p class="hint wide">{t('weeks_hint')}</p></fieldset>
        {#if touches(form.kind)}
          <label class="check"><input type="checkbox" checked={!!form.until} onchange={(e) => (form.until = e.target.checked ? '06:00' : '')}>{t('until')}</label>
          {#if form.until}<div class="field"><Time bind:value={form.until} /><p class="hint">{t('until_hint')}</p></div>{/if}
        {/if}
        <label><span>{t('without')}</span><input bind:value={form.without} maxlength="32" list="all-tags" autocomplete="off"><datalist id="all-tags">{#each tags as x}<option value={x}></option>{/each}</datalist></label>
        {#if form.kind !== 'report'}
          <label><span>{t('parallel')}</span><input type="number" min="1" max="50" bind:value={form.parallel} placeholder={t('as_settings')}></label>
          <label><span>{t('max_failures')}</span><input type="number" min="0" max="1000" bind:value={form.max_failures} placeholder={t('as_settings')}></label>
        {/if}
      </div></details>
      <label class="check"><input type="checkbox" bind:checked={form.enabled}>{t('active')}</label>
      <div class="buttons"><button class="btn main" disabled={!form.days.length}>{t('save')}</button></div>
    </form>
  {/if}
  {#if error}<p class="none error" role="alert">{error}</p>{/if}
  {#if schedules && !schedules.length && !form}<p class="none">{t('no_schedules')}</p>{/if}
  {#each schedules ?? [] as s (s.id)}
    <div class="row item">
      <button disabled={!can('admin')} onclick={() => edit(s)}>{s.name}</button>
      <span class="mid" title={times(s)}>{s.playbook || t('kind_' + s.kind)}, {times(s)}</span>
      <span class="mid">{t('used_by', s.count)}</span>
      <span class="mid">{s.enabled ? t('next_run', when(s.next)) : t('paused')}</span>
      <div class="buttons">{#if can('operator') && !s.partial}<button class="btn" onclick={() => (s.kind === 'search' || s.kind === 'report' ? now(s) : (starting = s))}>{t('run_now')}</button>{/if}{#if can('admin')}<button class="btn red" onclick={() => (deleting = s)}>{t('delete')}</button>{/if}</div>
      {#if s.progress}<p class="last">{s.progress.due ? t('wave_next', s.progress.stage + 1, s.waves.length + 1, when(s.progress.due)) : t('wave_now', s.progress.stage + 1, s.waves.length + 1)}
        {#if can('operator') && !s.partial}{#if s.progress.due}<button class="link" onclick={() => (starting = { ...s, wave: true })}>{t('wave_go')}</button>{/if} <button class="link" onclick={() => (leaving = s)}>{t('wave_leave')}</button>{/if}</p>{/if}
      {#if s.result || s.run_id}<p class="last low">{#if s.run_id}<a href={'#/runs/' + s.run_id}>{t('last_run')}, {when(s.last)}</a>{/if} {result(s)}</p>{/if}
    </div>
  {/each}
</div>
{#if starting}
  <Dialog title={t('run_now_title', starting.name)} text={starting.wave ? t('wave_go_text') : t('run_now_text', starting.count)} action={t('run_now')} onconfirm={() => (starting.wave ? waves(starting, 'now') : now(starting))} onclose={() => (starting = null)} />
{/if}
{#if leaving}<Dialog title={t('wave_leave')} text={t('wave_leave_text')} action={t('wave_leave')} danger onconfirm={() => waves(leaving, 'cancel')} onclose={() => (leaving = null)} />{/if}
{#if deleting}
  <Dialog title={t('confirm_delete', deleting.name)} text={t('delete_schedule_text')} action={t('delete')} danger
    onconfirm={async () => { await api('DELETE', '/schedules/' + deleting.id); form = null; await load(); }} onclose={() => (deleting = null)} />
{/if}

<style>
  .row{grid-template-columns:minmax(100px,1fr) minmax(0,2fr) 80px 210px auto;padding-inline-end:18px;height:auto;min-height:34px}
  .row .btn{padding:0 10px}.item .buttons{margin:5px 0}.wide{flex-basis:100%;margin:0}
  .waves{display:grid;gap:10px;border-inline-start:2px solid var(--line);padding-inline-start:14px}.wave{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr) auto;gap:8px;align-items:end}.wave .btn{height:32px}.link{text-decoration:underline;margin-inline-start:8px}
  :global(.touch) .wave .btn{height:46px}:global(.phone) .wave{grid-template-columns:minmax(0,1fr) auto}:global(.phone) .wave label:first-child{grid-column:1/-1}
  .last{grid-column:1/-1;margin:0;padding:0 0 8px}.last:empty{display:none}.last a{text-decoration:underline}
  .pad{padding:16px 18px;border-bottom:1px solid var(--line);max-width:none}.pad>*{max-width:560px}
  fieldset{border:0;margin:0;padding:0;display:flex;flex-wrap:wrap;gap:6px 14px}legend{padding:0 0 6px;color:var(--mid)}
</style>
