<script>
  import { api, app, clockTime, t, when, tr } from '../lib/app.svelte.js';
  import Dialog from '../lib/Dialog.svelte';
  import Time from '../lib/Time.svelte';
  let repositories = $state([]);
  api('GET', '/repositories').then((r) => (repositories = r), () => {});
  let schedules = $state(null), form = $state(null), deleting = $state(null), error = $state('');
  const load = async () => { try { schedules = await api('GET', '/schedules'); } catch (e) { error = e.text; } };
  load();
  const here = Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC';
  const zones = $derived([...new Set([here, form?.timezone ?? here, 'UTC', ...(Intl.supportedValuesOf?.('timeZone') ?? [])])]);
  const tags = $derived([...new Set((app.hosts ?? []).flatMap((h) => h.tags))].sort());
  const hosts = $derived((app.hosts ?? []).filter((h) => !h.is_self));
  // 1 January 2024 was a Monday, which is day 0.
  const day = (d, weekday = 'short') => new Date(Date.UTC(2024, 0, 1 + d)).toLocaleDateString(app.language, { weekday, timeZone: 'UTC' });
  const fields = ({ name, enabled, kind, days, time, timezone, target, tag, hosts, repository_id, playbook, snapshot }) => ({ name, enabled, kind, days, time, timezone, target, tag, hosts, repository_id, playbook, snapshot });
  const edit = (s) => { error = ''; form = s ? { id: s.id, ...fields($state.snapshot(s)) }
    : { name: '', enabled: true, kind: 'search', days: [0, 1, 2, 3, 4, 5, 6], time: '04:00', timezone: here, target: 'all', tag: tags[0] ?? '', hosts: [], repository_id: null, playbook: '', snapshot: true }; };
  const times = (s) => `${s.days.length === 7 ? t('every_day') : s.days.map((d) => day(d)).join(', ')}, ${clockTime(s.time)}${s.timezone === here ? '' : ` (${s.timezone})`}`;
  const result = (s) => s.result.startsWith('busy: ') ? t('r_some_busy', s.result.slice(6)) : ['missed', 'busy', 'no_hosts', 'error'].includes(s.result) ? t('r_' + s.result) : tr(s.result);
  async function send(id, body) {
    error = '';
    try { await (id ? api('PUT', '/schedules/' + id, body) : api('POST', '/schedules', body)); form = null; await load(); } catch (e) { error = e.text; }
  }
</script>

<div class="bar"><p><span>{t('schedules')}</span></p><button class="btn" onclick={() => (form ? (form = null) : edit())}>{form ? t('cancel') : t('add_schedule')}</button></div>
<div class="grid">
  {#if form}
    <form class="form pad" onsubmit={(e) => { e.preventDefault(); send(form.id, fields($state.snapshot(form))); }}>
      <label><span>{t('name')}</span><input bind:value={form.name} required maxlength="64" autocomplete="off"></label>
      <label><span>{t('what_runs')}</span><select bind:value={form.kind}><option value="search">{t('kind_search')}</option><option value="update">{t('kind_update')}</option>{#if repositories.some((r) => r.playbooks.length)}<option value="playbook">{t('kind_playbook')}</option>{/if}</select></label>
      {#if form.kind === 'playbook'}
        <label><span>{t('choose_playbook')}</span><select required value={form.playbook && `${form.repository_id}:${form.playbook}`} onchange={(e) => { const [id, ...path] = e.target.value.split(':'); form.repository_id = +id; form.playbook = path.join(':'); }}><option value=""></option>{#each repositories as r (r.id)}{#each r.playbooks as path}<option value={`${r.id}:${path}`}>{r.name}: {path}</option>{/each}{/each}</select><span class="hint">{t('approved_then')}</span></label>
        <label class="check"><input type="checkbox" bind:checked={form.snapshot}>{t('snapshot_first')}</label>
      {/if}
      {#if form.kind === 'update'}<p class="hint">{t('update_alone')}</p>{/if}
      <fieldset><legend>{t('days')}</legend>{#each [0, 1, 2, 3, 4, 5, 6] as d}<label class="check" title={day(d, 'long')}><input type="checkbox" value={d} bind:group={form.days}>{day(d)}</label>{/each}</fieldset>
      <div class="field"><span>{t('time')}</span><Time bind:value={form.time} /></div>
      <label><span>{t('timezone')}</span><select bind:value={form.timezone}>{#each zones as z}<option>{z}</option>{/each}</select></label>
      <label><span>{t('which_hosts')}</span><select bind:value={form.target}>{#each ['all', 'tag', 'hosts'] as x}<option value={x}>{t('target_' + x)}</option>{/each}</select></label>
      {#if form.target === 'tag'}
        <label><span>{t('tag')}</span><input bind:value={form.tag} required maxlength="32" list="tags" autocomplete="off"><datalist id="tags">{#each tags as x}<option value={x}></option>{/each}</datalist></label>
      {:else if form.target === 'hosts'}
        <fieldset>{#each hosts as h (h.id)}<label class="check"><input type="checkbox" value={h.id} bind:group={form.hosts}>{h.name}</label>{/each}</fieldset>
      {/if}
      <label class="check"><input type="checkbox" bind:checked={form.enabled}>{t('active')}</label>
      <div class="buttons"><button class="btn main" disabled={!form.days.length}>{t('save')}</button></div>
    </form>
  {/if}
  {#if error}<p class="none error" role="alert">{error}</p>{/if}
  {#if schedules && !schedules.length && !form}<p class="none">{t('no_schedules')}</p>{/if}
  {#each schedules ?? [] as s (s.id)}
    <div class="row">
      <button onclick={() => edit(s)}>{s.name}</button>
      <span class="mid" title={times(s)}>{s.playbook || t('kind_' + s.kind)}, {times(s)}</span>
      <span class="mid">{t('used_by', s.count)}</span>
      <span class="mid">{s.enabled ? t('next_run', when(s.next)) : t('paused')}</span>
      <button class="btn red" onclick={() => (deleting = s)}>{t('delete')}</button>
      {#if s.result || s.run_id}<p class="last low">{#if s.run_id}<a href={'#/runs/' + s.run_id}>{t('last_run')}, {when(s.last)}</a>{/if} {result(s)}</p>{/if}
    </div>
  {/each}
</div>
{#if deleting}
  <Dialog title={t('confirm_delete', deleting.name)} text={t('delete_schedule_text')} action={t('delete')} danger
    onconfirm={async () => { await api('DELETE', '/schedules/' + deleting.id); form = null; await load(); }} onclose={() => (deleting = null)} />
{/if}

<style>
  .row{grid-template-columns:minmax(100px,1fr) minmax(0,2fr) 80px 210px auto;padding-inline-end:18px;height:auto;min-height:34px}
  .row .btn{padding:0 10px}
  .last{grid-column:1/-1;margin:0;padding:0 0 8px}.last:empty{display:none}.last a{text-decoration:underline}
  .pad{padding:16px 18px;border-bottom:1px solid var(--line);max-width:none}.pad>*{max-width:560px}
  fieldset{border:0;margin:0;padding:0;display:flex;flex-wrap:wrap;gap:6px 14px}legend{padding:0 0 6px;color:var(--mid)}
  @media(max-width:700px){.row{grid-template-columns:minmax(0,1fr) auto}.row span{display:none}}
</style>
