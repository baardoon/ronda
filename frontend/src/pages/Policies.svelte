<script>
  import { can, api, clockTime, t } from '../lib/app.svelte.js';
  import Days from '../lib/Days.svelte';
  import Dialog from '../lib/Dialog.svelte';
  import Time from '../lib/Time.svelte';
  const always = () => ({ days: [0, 1, 2, 3, 4, 5, 6], since: '22:00', until: '06:00', timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC' });
  const empty = { name: '', security_only: false, exclude: '', snapshot: 'available', auto_rollback: false, reboot: 'never', removals: 'allow', restart_services: true, keep_services: '', clean: false, min_free_mb: 500, check_seconds: 25, snapshot_days: null, snapshot_max: 0, hours: null };
  let policies = $state(null), form = $state(null), deleting = $state(null), error = $state('');
  const load = async () => { try { policies = await api('GET', '/policies'); } catch (e) { error = e.text; } };
  load();
  const edit = (p) => { error = ''; form = p ? { ...p, exclude: p.exclude.join(' '), keep_services: p.keep_services.join(' ') } : { ...empty }; };
  const summary = (p) => [t(p.security_only ? 'only_security' : 'everything'), t('snap_' + p.snapshot), p.auto_rollback && t('auto_short'),
    p.reboot !== 'never' && t(p.reboot === 'always' ? 'reboot_always_short' : 'reboot_short'), p.removals === 'stop' && t('removals_short'), !p.restart_services && t('restart_never_short'), p.clean && t('clean_short'), p.snapshot_days != null && t('keep_days_short', p.snapshot_days || '∞'), p.snapshot_max && t('keep_most_short', p.snapshot_max), p.exclude.length && t('excluded_n', p.exclude.length), p.hours && `${clockTime(p.hours.since)} - ${clockTime(p.hours.until)}`].filter(Boolean).join(', ');
  const capital = (text) => text[0].toUpperCase() + text.slice(1);
  async function save(e) {
    e.preventDefault(); error = '';
    const { name, security_only, snapshot, auto_rollback, reboot, removals, restart_services, clean, min_free_mb, check_seconds, snapshot_days, snapshot_max, hours } = $state.snapshot(form);
    const list = (text) => text.split(/[\s,]+/).filter(Boolean);
    const body = { name, security_only, snapshot, auto_rollback, reboot, removals, restart_services, clean, min_free_mb, check_seconds, snapshot_days, snapshot_max, hours, exclude: list(form.exclude), keep_services: list(form.keep_services) };
    try {
      await (form.id ? api('PUT', '/policies/' + form.id, body) : api('POST', '/policies', body));
      form = null; await load();
    } catch (problem) { error = problem.text; }
  }
</script>

<div class="bar"><p><span>{t('policies')}</span></p>{#if can('admin')}<button class="btn" onclick={() => (form ? (form = null) : edit())}>{form ? t('cancel') : t('add_policy')}</button>{/if}</div>
<div class="grid">
  {#if form}
    <form class="form pad" onsubmit={save}>
      <label><span>{t('name')}</span><input bind:value={form.name} required maxlength="64" autocomplete="off"></label>
      <label><span>{t('what_updates')}</span><select bind:value={form.security_only}><option value={false}>{t('everything')}</option><option value={true}>{t('only_security')}</option></select></label>
      <label><span>{t('exclude')}</span><input bind:value={form.exclude} autocomplete="off" spellcheck="false" placeholder="linux-image-* postgresql-*"><span class="hint">{t('exclude_hint')}</span></label>
      <label><span>{t('snapshot_before')}</span><select bind:value={form.snapshot}>{#each ['available', 'always', 'never'] as x}<option value={x}>{capital(t('snap_' + x))}</option>{/each}</select></label>
      <label><span>{t('reboot_host')}</span><select bind:value={form.reboot}>{#each ['never', 'needed', 'always'] as x}<option value={x}>{t({ never: 'reboot_never', needed: 'reboot_if', always: 'reboot_always' }[x])}</option>{/each}</select></label>
      <label class="check"><input type="checkbox" bind:checked={form.auto_rollback} disabled={form.snapshot === 'never'}>{t('auto_rollback')}</label>
      {#if form.auto_rollback}<p class="error">{t('data_lost')}</p>{/if}
      <label class="check"><input type="checkbox" checked={!!form.hours} onchange={(e) => (form.hours = e.target.checked ? always() : null)}>{t('only_hours')}</label>
      {#if form.hours}
        <Days bind:value={form.hours.days} />
        <div class="buttons"><div class="field"><span>{t('hours_since')}</span><Time bind:value={form.hours.since} /></div><div class="field"><span>{t('hours_until')}</span><Time bind:value={form.hours.until} /></div></div>
        <p class="hint">{t('hours_hint', form.hours.timezone)}</p>
      {/if}
      <details><summary>{t('more_options')}</summary><div>
        {#if form.snapshot !== 'never'}
          <label><span>{t('keep_days')}</span><input type="number" min="0" max="365" bind:value={form.snapshot_days} placeholder={t('as_settings')}><span class="hint">{t('keep_days_hint')}</span></label>
          <label><span>{t('keep_most')}</span><input type="number" min="0" max="100" required bind:value={form.snapshot_max}><span class="hint">{t('keep_most_hint')}</span></label>
        {/if}
        <label><span>{t('removals')}</span><select bind:value={form.removals}><option value="allow">{t('removals_allow')}</option><option value="stop">{t('removals_stop')}</option></select></label>
        <label><span>{t('restart_services')}</span><select bind:value={form.restart_services}><option value={true}>{t('restart_auto')}</option><option value={false}>{t('reboot_never')}</option></select></label>
        {#if form.restart_services}<label><span>{t('keep_services')}</span><input bind:value={form.keep_services} autocomplete="off" spellcheck="false" placeholder="postgresql* mariadb"><span class="hint">{t('keep_services_hint')}</span></label>{/if}
        <label><span>{t('check_seconds')}</span><input type="number" min="0" max="1800" required bind:value={form.check_seconds}><span class="hint">{t('check_seconds_hint')}</span></label>
        <label><span>{t('min_free')}</span><input type="number" min="50" max="100000" required bind:value={form.min_free_mb}><span class="hint">{t('only_linux')}</span></label>
        <label class="check"><input type="checkbox" bind:checked={form.clean}>{t('clean')}</label>
      </div></details>
      <div class="buttons"><button class="btn main" disabled={form.hours && !form.hours.days.length}>{t('save')}</button></div>
    </form>
  {/if}
  {#if error}<p class="none error" role="alert">{error}</p>{/if}
  {#each policies ?? [] as p (p.id)}
    <div class="row item">
      <button disabled={!can('admin')} onclick={() => edit(p)}>{p.id === 1 && p.name === 'Default' ? t('default_policy') : p.name}</button><span class="mid" title={summary(p)}>{summary(p)}</span><span class="mid">{t('used_by', p.hosts)}</span>
      {#if can('admin')}<button class="btn red" disabled={p.id === 1 || p.hosts > 0} onclick={() => (deleting = p)}>{t('delete')}</button>{:else}<span></span>{/if}
    </div>
  {/each}
</div>
{#if deleting}
  <Dialog title={t('confirm_delete', deleting.name)} text={t('delete_policy_text')} action={t('delete')} danger
    onconfirm={async () => { await api('DELETE', '/policies/' + deleting.id); form = null; await load(); }} onclose={() => (deleting = null)} />
{/if}

<style>
  .row{grid-template-columns:minmax(100px,1fr) minmax(0,2fr) 90px auto;padding-inline-end:18px}
  .row .btn{padding:0 10px}
  .pad{padding:16px 18px;border-bottom:1px solid var(--line);max-width:none}.pad>*{max-width:560px}
</style>
