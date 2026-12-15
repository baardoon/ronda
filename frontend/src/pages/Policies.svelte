<script>
  import { api, t } from '../lib/app.svelte.js';
  import Dialog from '../lib/Dialog.svelte';
  const empty = { name: '', security_only: false, exclude: '', snapshot: 'available', auto_rollback: false, reboot: 'never' };
  let policies = $state(null), form = $state(null), deleting = $state(null), error = $state('');
  const load = async () => { try { policies = await api('GET', '/policies'); } catch (e) { error = e.text; } };
  load();
  const edit = (p) => { error = ''; form = p ? { ...p, exclude: p.exclude.join(' ') } : { ...empty }; };
  const summary = (p) => [t(p.security_only ? 'only_security' : 'everything'), t('snap_' + p.snapshot), p.auto_rollback && t('auto_short'),
    p.reboot === 'needed' && t('reboot_short'), p.exclude.length && t('excluded_n', p.exclude.length)].filter(Boolean).join(', ');
  const capital = (text) => text[0].toUpperCase() + text.slice(1);
  async function save(e) {
    e.preventDefault(); error = '';
    const { name, security_only, snapshot, auto_rollback, reboot } = form;
    const body = { name, security_only, snapshot, auto_rollback, reboot, exclude: form.exclude.split(/[\s,]+/).filter(Boolean) };
    try {
      await (form.id ? api('PUT', '/policies/' + form.id, body) : api('POST', '/policies', body));
      form = null; await load();
    } catch (problem) { error = problem.text; }
  }
</script>

<div class="bar"><p><span>{t('policies')}</span></p><button class="btn" onclick={() => (form ? (form = null) : edit())}>{form ? t('cancel') : t('add_policy')}</button></div>
<div class="grid">
  {#if form}
    <form class="form pad" onsubmit={save}>
      <label><span>{t('name')}</span><input bind:value={form.name} required maxlength="64" autocomplete="off"></label>
      <label><span>{t('what_updates')}</span><select bind:value={form.security_only}><option value={false}>{t('everything')}</option><option value={true}>{t('only_security')}</option></select></label>
      <label><span>{t('exclude')}</span><input bind:value={form.exclude} autocomplete="off" spellcheck="false" placeholder="linux-image-* postgresql-*"><span class="hint">{t('exclude_hint')}</span></label>
      <label><span>{t('snapshot_before')}</span><select bind:value={form.snapshot}>{#each ['available', 'always', 'never'] as x}<option value={x}>{capital(t('snap_' + x))}</option>{/each}</select></label>
      <label><span>{t('reboot_host')}</span><select bind:value={form.reboot}>{#each ['never', 'needed'] as x}<option value={x}>{t(x === 'needed' ? 'reboot_if' : 'reboot_never')}</option>{/each}</select></label>
      <label class="check"><input type="checkbox" bind:checked={form.auto_rollback} disabled={form.snapshot === 'never'}>{t('auto_rollback')}</label>
      {#if form.auto_rollback}<p class="error">{t('data_lost')}</p>{/if}
      <div class="buttons"><button class="btn main">{t('save')}</button></div>
    </form>
  {/if}
  {#if error}<p class="none error" role="alert">{error}</p>{/if}
  {#each policies ?? [] as p (p.id)}
    <div class="row">
      <button onclick={() => edit(p)}>{p.id === 1 && p.name === 'Default' ? t('default_policy') : p.name}</button><span class="mid" title={summary(p)}>{summary(p)}</span><span class="mid">{t('used_by', p.hosts)}</span>
      <button class="btn red" disabled={p.id === 1 || p.hosts > 0} onclick={() => (deleting = p)}>{t('delete')}</button>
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
  @media(max-width:600px){.row{grid-template-columns:minmax(0,1fr) auto}.row span{display:none}}
</style>
