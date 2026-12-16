<script>
  // For other programs. The key is shown once.
  import { api, app, t, when } from './app.svelte.js';
  import Copy from './Copy.svelte';
  import Dialog from './Dialog.svelte';
  import Roles from './Roles.svelte';
  let keys = $state([]), form = $state(null), made = $state(''), error = $state(''), deleting = $state(null);
  const load = async () => { keys = await api('GET', '/api-keys'); };
  load().catch((e) => (error = e.text));
  async function save(e) {
    e.preventDefault(); error = '';
    try { const { name, role, tags, days } = $state.snapshot(form); made = (await api('POST', '/api-keys', { name, role, tags, days: days || null })).key; form = null; await load(); } catch (x) { error = x.text; }
  }
</script>

<h2>{t('api_keys')}</h2>
<p class="mid">{t('api_keys_hint')} <a class="link" href="{app.url}/blob/main/docs/api.md" target="_blank" rel="noreferrer">{t('how_to_use')}</a></p>
{#if made}<div class="made"><p>{t('key_once')}</p><Copy text={made} /><div class="buttons"><button class="btn" onclick={() => (made = '')}>{t('done')}</button></div></div>{/if}
{#each keys as k (k.id)}
  <div class="one"><span><b>{k.name}</b> <code>{k.start}…</code><br><span class="low">{t('role_' + k.role)}{k.tags.length ? `: ${k.tags.join(', ')}` : ''} · {k.expires ? t(k.expires * 1000 < Date.now() ? 'expired' : 'expires', when(k.expires)) : t('no_expiry')} · {t('u_used', when(k.used))}</span></span>
    <button class="btn red" onclick={() => (deleting = k)}>{t('delete')}</button></div>
{/each}
{#if form}
  <form class="form" onsubmit={save}>
    <label><span>{t('name')}</span><input bind:value={form.name} required maxlength="64" autocomplete="off" placeholder="Grafana"></label>
    <Roles bind:role={form.role} bind:tags={form.tags} admin={false} />
    <label><span>{t('lasts')}</span><select bind:value={form.days}>{#each [30, 90, 365, 0] as n}<option value={n}>{n ? t('days_n', n) : t('no_expiry')}</option>{/each}</select></label>
    <div class="buttons"><button class="btn main">{t('create_key')}</button><button type="button" class="btn" onclick={() => (form = null)}>{t('cancel')}</button></div>
  </form>
{:else}<div class="buttons"><button class="btn" onclick={() => { made = ''; form = { name: '', role: 'viewer', tags: [], days: 365 }; }}>{t('add_api_key')}</button></div>{/if}
{#if error}<p class="error" role="alert">{error}</p>{/if}
{#if deleting}<Dialog title={t('confirm_delete', deleting.name)} text={t('delete_key_text')} action={t('delete')} danger onconfirm={async () => { await api('DELETE', '/api-keys/' + deleting.id); await load(); }} onclose={() => (deleting = null)} />{/if}

<style>.one{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:8px;align-items:center;padding:8px 0;border-bottom:1px solid var(--line);overflow-wrap:anywhere}.made{display:grid;gap:12px;padding:12px 0;border-block:1px solid var(--line)}.form{max-width:none}.link{text-decoration:underline}code{color:var(--low)}</style>
