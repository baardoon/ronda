<script>
  import { api, app, t, when } from './app.svelte.js';
  import Dialog from './Dialog.svelte';
  let hooks = $state([]), form = $state(null), deleting = $state(null), note = $state({}), busy = $state(false);
  const load = async () => { hooks = await api('GET', '/webhooks'); };
  const act = async (id, action) => {
    busy = true; note = {};
    try { await action(); await load(); } catch (e) { note = { id, text: e.text }; }
    busy = false;
  };
  act(0, async () => {});
  const save = (e) => { e.preventDefault(); act(0, async () => {
    const body = { name: form.name, wanted: form.wanted, language: app.language, url: form.url.trim() || null };
    await (form.id ? api('PUT', '/webhooks/' + form.id, body) : api('POST', '/webhooks', body));
    form = null;
  }); };
  const test = (h) => act(h.id, async () => { await api('POST', `/webhooks/${h.id}/test`); note = { id: h.id, ok: true, text: t('sent') }; });
</script>

<h2>{t('notifications')}</h2>
{#if !hooks.length && !form}<p class="hint">{t('no_webhooks')}</p>{/if}
{#each hooks as h (h.id)}
  <div class="hook">
    <button class="name" onclick={() => { note = {}; form = { id: h.id, name: h.name, wanted: h.wanted, url: '' }; }}>{h.name}</button>
    <button class="btn" disabled={busy} onclick={() => test(h)}>{t('send_test')}</button>
    <button class="btn red" disabled={busy} onclick={() => (deleting = h)}>{t('delete')}</button>
    <p class="low">{h.server}. {t('wanted_' + h.wanted)}. {h.sent ? `${t('sent')}: ${when(h.sent)}` : ''}</p>
    {#if note.id === h.id}<p class={note.ok ? 'good' : 'error'} role="status">{note.text}</p>{:else if h.error}<p class="error">{h.error}</p>{/if}
  </div>
{/each}
{#if form}
  <form class="form" onsubmit={save}>
    <label><span>{t('name')}</span><input bind:value={form.name} required maxlength="64" autocomplete="off"></label>
    <label><span>URL</span><input type="password" bind:value={form.url} required={!form.id} maxlength="2000" autocomplete="new-password" placeholder={form.id ? t('sudo_saved') : 'https://'}><span class="hint">{t('webhook_hint')}</span></label>
    <label><span>{t('wanted')}</span><select bind:value={form.wanted}>{#each ['problems', 'changes', 'always'] as x}<option value={x}>{t('wanted_' + x)}</option>{/each}</select></label>
    <div class="buttons"><button class="btn main" disabled={busy}>{t('save')}</button><button type="button" class="btn" onclick={() => (form = null)}>{t('cancel')}</button></div>
  </form>
{:else}
  <div class="buttons"><button class="btn" onclick={() => { note = {}; form = { name: '', wanted: 'problems', url: '' }; }}>{t('add_webhook')}</button></div>
{/if}
{#if note.id === 0}<p class="error" role="alert">{note.text}</p>{/if}
{#if deleting}
  <Dialog title={t('confirm_delete', deleting.name)} text="" action={t('delete')} danger
    onconfirm={async () => { await api('DELETE', '/webhooks/' + deleting.id); form = null; await load(); }} onclose={() => (deleting = null)} />
{/if}

<style>
  .hook{display:grid;grid-template-columns:minmax(0,1fr) auto auto;gap:6px;align-items:center;padding:6px 0;border-bottom:1px solid var(--line)}
  .hook p{grid-column:1/-1;margin:0}.name{text-align:start;overflow:hidden;text-overflow:ellipsis}
</style>
