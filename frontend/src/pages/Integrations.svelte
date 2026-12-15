<script>
  // Knows no platform: each integration declares the fields it needs.
  import { api, t } from '../lib/app.svelte.js';
  import Dialog from '../lib/Dialog.svelte';
  let data = $state(null), form = $state(null), deleting = $state(null), error = $state(''), busy = $state(false), seen = $state(''), accepted = $state(false);
  const load = async () => { try { data = await api('GET', '/integrations'); } catch (e) { error = e.text; } };
  load();
  const kind = $derived(data?.kinds.find((k) => k.kind === form?.kind));
  function edit(saved) {
    error = ''; seen = saved?.config.fingerprint ?? ''; accepted = !!seen;
    form = saved ? { id: saved.id, kind: saved.kind, name: saved.name, config: { ...saved.config }, secret: '' } : { kind: data.kinds[0].kind, name: '', config: {}, secret: '' };
  }
  async function work(action) { busy = true; error = ''; try { await action(); } catch (e) { error = e.text; } busy = false; }
  const config = () => ({ ...$state.snapshot(form.config), fingerprint: seen });
  const read = () => work(async () => {
    const found = (await api('POST', '/integrations/fingerprint', { kind: form.kind, config: config() })).fingerprint;
    accepted = found === seen && accepted; seen = found;
  });
  const save = (e) => { e.preventDefault(); work(async () => {
    const body = { kind: form.kind, name: form.name, config: config(), secret: form.secret || (form.id ? null : '') };
    await (form.id ? api('PUT', '/integrations/' + form.id, body) : api('POST', '/integrations', body));
    form = null; await load();
  }); };
</script>

<div class="bar"><p><span>{t('integrations')}</span></p><button class="btn" disabled={!data} onclick={() => (form ? (form = null) : edit())}>{form ? t('cancel') : t('add_integration')}</button></div>
<div class="grid">
  {#if form && kind}
    <form class="form pad" onsubmit={save}>
      <label><span>{t('platform')}</span><select bind:value={form.kind} disabled={!!form.id}>{#each data.kinds as k}<option value={k.kind}>{k.title}</option>{/each}</select></label>
      <label><span>{t('name')}</span><input bind:value={form.name} required maxlength="64" autocomplete="off"></label>
      {#each kind.fields as f}
        <label><span>{f.label}</span>
          {#if f.secret}<input type="password" bind:value={form.secret} required={!form.id} autocomplete="new-password" placeholder={form.id ? t('sudo_saved') : ''}>
          {:else}<input bind:value={form.config[f.name]} required placeholder={f.example} autocomplete="off" spellcheck="false">{/if}
        </label>
      {/each}
      {#if kind.pinned}
        <div class="field"><span>{t('certificate')}</span>
          <p class="hint">{t('certificate_hint')}</p>
          {#if seen}<code class="code">{seen}</code><label class="check"><input type="checkbox" required bind:checked={accepted}>{t('identity_ok')}</label>{/if}
          <div class="buttons"><button type="button" class="btn" disabled={busy} onclick={read}>{t(seen ? 'read_again' : 'read_identity')}</button>
            {#if seen}<button type="button" class="btn" onclick={() => { seen = ''; accepted = false; }}>{t('remove')}</button>{/if}</div>
        </div>
      {/if}
      <div class="buttons"><button class="btn main" disabled={busy}>{busy ? t('testing') : t('save_test')}</button></div>
    </form>
  {/if}
  {#if error}<p class="none error" role="alert">{error}</p>{/if}
  {#if data && !data.saved.length && !form}<p class="none">{t('no_integrations')}</p>{/if}
  {#each data?.saved ?? [] as i (i.id)}
    <div class="row">
      <button onclick={() => edit(i)}>{i.name}</button><span class="mid">{data.kinds.find((k) => k.kind === i.kind)?.title}</span><span class="mid">{t('used_by', i.hosts)}</span>
      <button class="btn red" disabled={i.hosts > 0} onclick={() => (deleting = i)}>{t('delete')}</button>
    </div>
  {/each}
</div>
{#if deleting}
  <Dialog title={t('confirm_delete', deleting.name)} text={deleting.snapshots ? t('delete_integration_text', deleting.snapshots) : t('delete_text')} action={t('delete')} danger
    onconfirm={async () => { await api('DELETE', '/integrations/' + deleting.id); await load(); }} onclose={() => (deleting = null)} />
{/if}

<style>
  .row{grid-template-columns:minmax(0,1fr) minmax(0,1fr) 120px auto;padding-inline-end:18px}
  .row .btn{padding:0 10px}
  .pad{padding:16px 18px;border-bottom:1px solid var(--line);max-width:none}.pad>*{max-width:560px}
  @media(max-width:600px){.row{grid-template-columns:minmax(0,1fr) auto}.row span{display:none}}
</style>
