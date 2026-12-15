<script>
  import { api, t } from '../lib/app.svelte.js';
  import Copy from '../lib/Copy.svelte';
  import Dialog from '../lib/Dialog.svelte';
  let keys = $state(null), open = $state(null), adding = $state(false), deleting = $state(null), error = $state('');
  let mode = $state('generate'), name = $state(''), secret = $state(''), passphrase = $state('');
  const load = async () => { try { keys = await api('GET', '/keys'); } catch (e) { error = e.text; } };
  load();
  async function add(e) {
    e.preventDefault(); error = '';
    try {
      const created = await api('POST', '/keys', mode === 'import' ? { name, private: secret, passphrase } : { name });
      name = secret = passphrase = ''; adding = false; open = created.id;
      await load();
    } catch (problem) { error = problem.text; }
  }
</script>

<div class="bar"><p><span>{t('keys')}</span></p><button class="btn" onclick={() => (adding = !adding)}>{adding ? t('cancel') : t('add_key')}</button></div>
<div class="grid">
  {#if adding}
    <form class="form pad" onsubmit={add}>
      <div class="tabs">{#each ['generate', 'import'] as m}<button type="button" aria-pressed={mode === m} onclick={() => (mode = m)}>{t('key_' + m)}</button>{/each}</div>
      <label><span>{t('name')}</span><input bind:value={name} required maxlength="64" autocomplete="off"></label>
      {#if mode === 'import'}
        <label><span>{t('private_key')}</span><textarea bind:value={secret} required spellcheck="false" autocomplete="off" placeholder="-----BEGIN OPENSSH PRIVATE KEY-----"></textarea><span class="hint">{t('private_hint')}</span></label>
        <label><span>{t('passphrase')}</span><input bind:value={passphrase} type="password" autocomplete="off"></label>
      {/if}
      <div class="buttons"><button class="btn main">{t('save')}</button></div>
    </form>
  {/if}
  {#if error}<p class="none error" role="alert">{error}</p>{/if}
  {#if keys && !keys.length && !adding}<p class="none">{t('no_keys')}</p>{/if}
  {#each keys ?? [] as key (key.id)}
    <div class="row item">
      <button aria-expanded={open === key.id} onclick={() => (open = open === key.id ? null : key.id)}>{key.name}</button>
      <span class="mid">{t('used_by', key.hosts)}</span>
      <button class="btn red" disabled={key.hosts > 0} onclick={() => (deleting = key)}>{t('delete')}</button>
    </div>
    {#if open === key.id}<div class="pad open"><p class="mid">{t('public_key')}</p><Copy text={key.public} /></div>{/if}
  {/each}
</div>
{#if deleting}
  <Dialog title={t('confirm_delete', deleting.name)} text={t('delete_text')} action={t('delete')} danger
    onconfirm={async () => { await api('DELETE', '/keys/' + deleting.id); await load(); }} onclose={() => (deleting = null)} />
{/if}

<style>
  .row{grid-template-columns:minmax(0,1fr) 120px auto;padding-inline-end:18px}
  .row .btn{padding:0 10px}
  .pad{padding:16px 18px;border-bottom:1px solid var(--line)}
  .open{display:grid;gap:8px;max-width:760px}
  .form.pad{max-width:none}.form.pad>*{max-width:560px}
</style>
