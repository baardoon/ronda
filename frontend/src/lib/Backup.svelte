<script>
  import { api, app, t } from './app.svelte.js';
  let password = $state(''), secret = $state(''), busy = $state(false), error = $state(''), done = $state(false);
  async function download(e) {
    e.preventDefault(); busy = true; error = ''; done = false;
    try {
      const file = await api('POST', '/copy', { password, secret }, true);
      const link = Object.assign(document.createElement('a'), { href: URL.createObjectURL(file), download: `${app.project}-${new Date().toISOString().slice(0, 10)}.copy` });
      link.click(); setTimeout(() => URL.revokeObjectURL(link.href), 10000);
      password = secret = ''; done = true;
    } catch (problem) { error = problem.text; }
    busy = false;
  }
</script>

<form class="form" onsubmit={download}>
  <h2>{t('app_copy')}</h2>
  <p class="hint">{t('copy_hint')}</p>
  <input type="text" autocomplete="username" value={app.user} hidden readonly>
  {#if !app.external}<label><span>{t('current_password')}</span><input type="password" required autocomplete="current-password" bind:value={password}></label>{/if}
  <label><span>{t('copy_secret')}</span><input type="password" required minlength="12" maxlength="256" autocomplete="new-password" bind:value={secret}><span class="hint">{t('copy_secret_hint')}</span></label>
  <div class="buttons"><button class="btn" disabled={busy}>{t(busy ? 'preparing' : 'download')}</button>{#if done}<span class="good" role="status">{t('copy_done')}</span>{/if}{#if error}<span class="error" role="alert">{error}</span>{/if}</div>
</form>
