<script>
  // Each channel declares its fields: only their names are known here.
  import { api, app, t, when } from './app.svelte.js';
  import Dialog from './Dialog.svelte';
  let kinds = $state([]), saved = $state([]), form = $state(null), deleting = $state(null), note = $state({}), busy = $state(false), chats = $state(null);
  const load = async () => { ({ kinds, saved } = await api('GET', '/channels')); };
  const act = async (id, action) => {
    busy = true; note = {};
    try { await action(); } catch (e) { note = { id, text: e.text }; }
    busy = false;
  };
  act(0, load);
  const fields = (kind) => kinds.find((k) => k.kind === kind)?.fields ?? [];
  const clean = (kind) => Object.fromEntries(fields(kind).filter((f) => !f.secret).map((f) => [f.name, f.default ?? '']));
  function open(c) {
    note = {}; chats = null;
    form = c ? { id: c.id, kind: c.kind, name: c.name, wanted: c.wanted, config: { ...c.config }, secret: '', has: c.has_secret }
      : { kind: kinds[0].kind, name: '', wanted: 'problems', config: clean(kinds[0].kind), secret: '' };
  }
  const save = (e) => { e.preventDefault(); act(0, async () => {
    const body = { kind: form.kind, name: form.name, wanted: form.wanted, language: app.language, config: $state.snapshot(form.config), secret: form.secret.trim() || null };
    await (form.id ? api('PUT', '/channels/' + form.id, body) : api('POST', '/channels', body));
    form = null; await load();
  }); };
  const find = () => act(0, async () => {
    chats = await api('POST', '/channels/telegram-chats', { token: form.secret });
    if (chats.length) form.config.chat = chats[0].id;
  });
  const test = (c) => act(c.id, async () => { await api('POST', `/channels/${c.id}/test`); await load(); note = { id: c.id, ok: true, text: t('sent') }; });
</script>

<h2>{t('notifications')}</h2>
{#if !saved.length && !form}<p class="hint">{t('no_channels')}</p>{/if}
{#each saved as c (c.id)}
  <div class="hook">
    <button class="name" onclick={() => open(c)}>{c.name}</button>
    <button class="btn" disabled={busy} onclick={() => test(c)}>{t('send_test')}</button>
    <button class="btn red" disabled={busy} onclick={() => (deleting = c)}>{t('delete')}</button>
    <p class="low">{t('channel_' + c.kind)}, {c.detail}. {t('wanted_' + c.wanted)}.{c.sent ? ` ${t('last_sent', when(c.sent))}` : ''}</p>
    {#if note.id === c.id}<p class={note.ok ? 'good' : 'error'} role="status">{note.text}</p>{:else if c.error}<p class="error">{c.error}</p>{/if}
  </div>
{/each}
{#if form}
  <form class="form" onsubmit={save}>
    <label><span>{t('channel')}</span><select bind:value={form.kind} disabled={!!form.id} onchange={() => { form.config = clean(form.kind); form.secret = ''; chats = null; note = {}; }}>{#each kinds as k}<option value={k.kind}>{t('channel_' + k.kind)}</option>{/each}</select></label>
    <p class="hint">{t('hint_' + form.kind)}</p>
    <label><span>{t('name')}</span><input bind:value={form.name} required maxlength="64" autocomplete="off"></label>
    {#each fields(form.kind) as f (form.kind + f.name)}
      <label><span>{t('c_' + f.name)}{f.optional ? ` (${t('optional')})` : ''}</span>
        {#if f.secret}<input type="password" bind:value={form.secret} required={!f.optional && !form.id} maxlength="2000" autocomplete="new-password" placeholder={form.has ? t('sudo_saved') : f.example ?? ''}>
        {:else if f.options}<select bind:value={form.config[f.name]}>{#each f.options as o}<option value={o}>{t('security_' + o)}</option>{/each}</select>
        {:else}<input bind:value={form.config[f.name]} required={!f.optional} maxlength="1000" autocomplete="off" spellcheck="false" placeholder={f.example ?? ''}>{/if}
      </label>
      {#if form.kind === 'telegram' && f.name === 'token'}
        <div class="buttons"><button type="button" class="btn" disabled={busy || !form.secret} onclick={find}>{t('find_chat')}</button></div>
        {#if chats?.length}<label><span>{t('found_chats')}</span><select bind:value={form.config.chat}>{#each chats as c}<option value={c.id}>{c.name}</option>{/each}</select></label>
        {:else if chats}<p class="error" role="status">{t('no_chats')}</p>{/if}
      {/if}
    {/each}
    <label><span>{t('wanted')}</span><select bind:value={form.wanted}>{#each ['problems', 'changes', 'always'] as x}<option value={x}>{t('wanted_' + x)}</option>{/each}</select></label>
    <div class="buttons"><button class="btn main" disabled={busy}>{t('save')}</button><button type="button" class="btn" onclick={() => { form = null; note = {}; }}>{t('cancel')}</button></div>
  </form>
{:else}
  <div class="buttons"><button class="btn" disabled={!kinds.length} onclick={() => open()}>{t('add_channel')}</button></div>
{/if}
{#if note.id === 0}<p class="error" role="alert">{note.text}</p>{/if}
{#if deleting}
  <Dialog title={t('confirm_delete', deleting.name)} text="" action={t('delete')} danger
    onconfirm={async () => { await api('DELETE', '/channels/' + deleting.id); form = null; await load(); }} onclose={() => (deleting = null)} />
{/if}

<style>
  .hook{display:grid;grid-template-columns:minmax(0,1fr) auto auto;gap:6px;align-items:center;padding:6px 0;border-bottom:1px solid var(--line)}
  .hook p{grid-column:1/-1;margin:0}.name{text-align:start;overflow:hidden;text-overflow:ellipsis}
</style>
