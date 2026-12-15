<script>
  import { api, app, t, when } from './app.svelte.js';
  import Dialog from './Dialog.svelte';
  import { add, possible } from './passkeys.js';
  let saved = $state([]), adding = $state(false), name = $state(''), password = $state(''), code = $state(''), error = $state(''), busy = $state(false), deleting = $state(null);
  const load = async () => { saved = await api('GET', '/passkeys'); };
  load().catch((e) => (error = e.text));
  const cancel = () => { adding = false; name = password = code = error = ''; };
  async function save(e) {
    e.preventDefault(); busy = true; error = '';
    try { await add(name, password, code); cancel(); await load(); } catch (problem) { error = problem.text ?? String(problem); code = ''; }
    busy = false;
  }
</script>

<h2>{t('passkeys')}</h2>
<p class="mid">{t('passkeys_hint')}</p>
{#each saved as p (p.id)}
  <div class="one"><span>{p.name}<br><span class="low">{p.origin.replace('https://', '')}. {t('passkey_used', when(p.used))}</span></span>
    <button class="btn red" onclick={() => (deleting = p)}>{t('delete')}</button></div>
{/each}
{#if !possible}<p class="hint">{t('passkeys_need')}</p>
{:else if adding}
  <form class="form" onsubmit={save}>
    <label><span>{t('passkey_name')}</span><input bind:value={name} required maxlength="64" autocomplete="off"></label>
    <label><span>{t('current_password')}</span><input type="password" required autocomplete="current-password" bind:value={password}></label>
    {#if app.second_factor}<label><span>{t('phone_code')}</span><input bind:value={code} required maxlength="20" autocomplete="one-time-code" spellcheck="false"></label>{/if}
    <div class="buttons"><button class="btn main" disabled={busy}>{t('add_passkey')}</button><button type="button" class="btn" onclick={cancel}>{t('cancel')}</button></div>
  </form>
{:else}<div class="buttons"><button class="btn" onclick={() => (adding = true)}>{t('add_passkey')}</button></div>{/if}
{#if error}<p class="error" role="alert">{error}</p>{/if}
{#if deleting}
  <Dialog title={t('confirm_delete', deleting.name)} text={t('delete_passkey_text')} action={t('delete')} danger
    onconfirm={async () => { await api('DELETE', '/passkeys/' + deleting.id); await load(); }} onclose={() => (deleting = null)} />
{/if}

<style>.one{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:8px;align-items:center;padding:6px 0;border-bottom:1px solid var(--line);overflow-wrap:anywhere}.form{max-width:none}</style>
