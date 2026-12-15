<script>
  import { api, app, loadSession, t } from '../lib/app.svelte.js';
  let code = $state(''), name = $state(''), password = $state(''), error = $state(''), busy = $state(false);
  async function enter(e) {
    e.preventDefault();
    busy = true; error = '';
    try {
      await (app.setup ? api('POST', '/setup', { code, name, password, language: app.language }) : api('POST', '/login', { name, password }));
      password = '';
      await loadSession();
    } catch (problem) { error = problem.text; }
    busy = false;
  }
</script>

<div class="gate">
  <form onsubmit={enter}>
    <h1>{app.project}</h1>
    {#if app.setup}
      <p>{t('welcome')}</p>
      <label><span>{t('code')}</span><input bind:value={code} required autocomplete="off" spellcheck="false"></label>
      <p class="hint">{t('setup_hint')}</p>
    {/if}
    <label><span>{t('user')}</span><input bind:value={name} required maxlength="64" autocomplete="username"></label>
    <label><span>{t('password')}</span><input bind:value={password} type="password" required minlength={app.setup ? 10 : 1} autocomplete={app.setup ? 'new-password' : 'current-password'}></label>
    {#if app.setup}<p class="hint">{t('password_hint')}</p>{/if}
    {#if error}<p class="error" role="alert">{error}</p>{/if}
    <div class="buttons"><button class="btn main" disabled={busy}>{app.setup ? t('create') : t('login')}</button></div>
  </form>
</div>
