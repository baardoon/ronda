<script>
  import { api, app, loadSession, t, when } from './app.svelte.js';
  import Copy from './Copy.svelte';
  import Dialog from './Dialog.svelte';
  import Roles from './Roles.svelte';
  let people = $state([]), form = $state(null), link = $state(null), error = $state(''), deleting = $state(null), resetting = $state(null), required = $state(false);
  const load = async () => { [people, { second_factor: required }] = await Promise.all([api('GET', '/users'), api('GET', '/security')]); };
  async function act(action) { error = ''; try { await action(); } catch (e) { error = e.text ?? String(e); } }
  act(load);
  const shown = (made, name) => (link = { name, url: `${location.origin}/#/invitation/${made.token}`, until: made.until });
  const save = (e) => { e.preventDefault(); act(async () => {
    const { id, name, role, tags, disabled } = $state.snapshot(form);
    if (id) await api('PUT', '/users/' + id, { role, tags, disabled });
    else shown(await api('POST', '/users', { name, role, tags }), name);
    form = null; await load(); if (id) await loadSession();
  }); };
  const standing = (p) => p.disabled ? t('u_disabled') : p.invited ? t('u_invited', when(p.invited)) : !p.ready ? t('u_not_ready') : t('u_seen', when(p.seen));
</script>

<h2>{t('people')}</h2>
{#if link}<div class="made"><p>{t('link_for', link.name, when(link.until))}</p><Copy text={link.url} /><div class="buttons"><button class="btn" onclick={() => (link = null)}>{t('done')}</button></div></div>{/if}
<div>
  {#each people as p (p.id)}
    <div class="one" class:low={p.disabled}>
      <button class="name" onclick={() => (form = form?.id === p.id ? null : { ...p, tags: [...p.tags] })}>{p.name}</button><span class="mid">{t('role_' + p.role)}{p.tags.length ? `: ${p.tags.join(', ')}` : ''}</span>
      <span class="low">{[p.external && t('by_company'), (p.second_factor || p.passkeys) && t('with_factor'), standing(p)].filter(Boolean).join(' · ')}</span>
      {#if form?.id === p.id}
        <form class="form" onsubmit={save}>
          {#if p.external}<p class="hint">{t('external_hint')}</p>{:else}<Roles bind:role={form.role} bind:tags={form.tags} />{/if}
          {#if p.name !== app.user}<label class="check"><input type="checkbox" bind:checked={form.disabled}>{t('disabled_hint')}</label>{/if}
          <div class="buttons"><button class="btn main">{t('save')}</button><button type="button" class="btn" onclick={() => (form = null)}>{t('cancel')}</button>
            {#if !p.external}<button type="button" class="btn" onclick={() => act(async () => { shown(await api('POST', `/users/${p.id}/link`), p.name); form = null; await load(); })}>{t(p.ready ? 'new_password_link' : 'new_link')}</button>{/if}
            {#if p.name !== app.user}{#if p.second_factor || p.passkeys}<button type="button" class="btn" onclick={() => (resetting = p)}>{t('lost_phone')}</button>{/if}<button type="button" class="btn red" onclick={() => (deleting = p)}>{t('delete')}</button>{/if}</div>
        </form>
      {/if}
    </div>
  {/each}
</div>
{#if form && !form.id}
  <form class="form" onsubmit={save}>
    <label><span>{t('user')}</span><input bind:value={form.name} required maxlength="64" pattern="[^:]+" autocomplete="off" spellcheck="false"></label>
    <Roles bind:role={form.role} bind:tags={form.tags} />
    <p class="hint">{t('invite_hint')}</p>
    <div class="buttons"><button class="btn main">{t('invite')}</button><button type="button" class="btn" onclick={() => (form = null)}>{t('cancel')}</button></div>
  </form>
{:else if !form}<div class="buttons"><button class="btn" onclick={() => { link = null; form = { name: '', role: 'operator', tags: [] }; }}>{t('add_person')}</button></div>{/if}
<label class="check"><input type="checkbox" checked={required} onchange={(e) => act(async () => { const box = e.target; try { await api('PUT', '/security', { second_factor: box.checked }); } finally { await load(); box.checked = required; } })}>{t('factor_for_all')}</label>
{#if error}<p class="error" role="alert">{error}</p>{/if}
{#if deleting}<Dialog title={t('confirm_delete', deleting.name)} text={t('delete_person_text')} action={t('delete')} danger onconfirm={async () => { await api('DELETE', '/users/' + deleting.id); form = null; await load(); }} onclose={() => (deleting = null)} />{/if}
{#if resetting}<Dialog title={t('lost_phone')} text={t('lost_phone_text', resetting.name)} action={t('go_on')} danger onconfirm={async () => { await api('POST', `/users/${resetting.id}/second-factor/remove`); form = null; await load(); }} onclose={() => (resetting = null)} />{/if}

<style>
  .one{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.3fr);gap:2px 14px;padding:9px 0;border-bottom:1px solid var(--line);overflow-wrap:anywhere}.one .low{grid-column:1/-1}
  .name{text-align:start;font-weight:600}.name:hover{text-decoration:underline}.one .form,.made{grid-column:1/-1;display:grid;gap:12px;padding:10px 0 12px}.made{border-block:1px solid var(--line)}.form{max-width:none}
</style>
