<script>
  // With the link that someone who administers has given: choosing the password.
  import Logo from '../lib/Logo.svelte';
  import { api, app, go, loadSession, t } from '../lib/app.svelte.js';
  let { token } = $props();
  let password = $state(''), error = $state(''), busy = $state(false);
  async function enter(e) {
    e.preventDefault(); busy = true; error = '';
    try { await api('POST', '/invitation', { token, password }); app.user = null; await loadSession(); go('/hosts'); } catch (x) { error = x.text; }
    busy = false;
  }
</script>

<div class="gate"><form onsubmit={enter}>
  <Logo size={108} /><h1>{app.project}</h1>
  <p>{t('choose_password')}</p>
  <label><span>{t('new_password')}</span><input bind:value={password} type="password" required minlength="10" maxlength="256" autocomplete="new-password"><span class="hint">{t('password_hint')}</span></label>
  {#if error}<p class="error" role="alert">{error}</p>{/if}
  <div class="buttons"><button class="btn main" disabled={busy}>{t('save')}</button></div>
</form></div>
