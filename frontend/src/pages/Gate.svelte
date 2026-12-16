<script>
  import Logo from '../lib/Logo.svelte';
  import { api, app, loadSession, t } from '../lib/app.svelte.js';
  import { enter as touch, possible } from '../lib/passkeys.js';
  // It came back from the service of the company without getting in.
  const refused = $derived(app.path.startsWith('/sso/') ? t('e_' + app.path.slice(5)) : '');
  let code = $state(''), name = $state(''), password = $state(''), digits = $state(''), asked = $state(false), error = $state(''), busy = $state(false);
  async function enter(e) {
    e.preventDefault();
    busy = true; error = '';
    try {
      await (app.setup ? api('POST', '/setup', { code, name, password, language: app.language }) : api('POST', '/login', { name, password, code: digits }));
      password = digits = ''; asked = false;
      await loadSession();
    } catch (problem) {
      if (problem.code === 'code_required') asked = true; else error = problem.text;
      digits = '';
    }
    busy = false;
  }
  let restoring = $state(false), files = $state(null), secret = $state(''), restored = $state(false);
  async function restore(e) {
    e.preventDefault(); busy = true; error = '';
    try {
      await api('POST', '/restore', files[0], { 'X-Setup-Code': encodeURIComponent(code.trim()), 'X-Copy-Password': encodeURIComponent(secret) });
      restoring = false; restored = true; secret = code = ''; await loadSession();
    } catch (problem) { error = problem.text; }
    busy = false;
  }
  async function passkey() {
    busy = true; error = '';
    try { await touch(); await loadSession(); } catch (problem) { error = problem.text; }
    busy = false;
  }
</script>

<div class="gate">
  {#if app.setup && restoring}
  <form onsubmit={restore}>
    <Logo size={108} />
    <h1>{app.project}</h1>
    <p>{t('restore_hint')}</p>
    <label><span>{t('code')}</span><input bind:value={code} required autocomplete="off" spellcheck="false"></label>
    <p class="hint">{t('setup_hint')}</p>
    <label><span>{t('copy_file')}</span><input type="file" required accept=".copy" bind:files></label>
    <label><span>{t('copy_secret')}</span><input type="password" required autocomplete="off" bind:value={secret}></label>
    {#if error}<p class="error" role="alert">{error}</p>{/if}
    <div class="buttons"><button class="btn main" disabled={busy}>{t(busy ? 'restoring' : 'restore')}</button><button type="button" class="btn" disabled={busy} onclick={() => { restoring = false; error = ''; }}>{t('cancel')}</button></div>
  </form>
  {:else}
  <form onsubmit={enter}>
    <Logo size={108} />
    <h1>{app.project}</h1>
    {#if restored}<p class="good" role="status">{t('restored')}</p>{/if}
    {#if app.setup}
      <p>{t('welcome')}</p>
      <label><span>{t('code')}</span><input bind:value={code} required autocomplete="off" spellcheck="false"></label>
      <p class="hint">{t('setup_hint')}</p>
    {/if}
    <label><span>{t('user')}</span><input bind:value={name} required maxlength="64" autocomplete="username"></label>
    <label><span>{t('password')}</span><input bind:value={password} type="password" required minlength={app.setup ? 10 : 1} autocomplete={app.setup ? 'new-password' : 'current-password'}></label>
    {#if asked}<label><span>{t('phone_code')}</span><input {@attach (node) => node.focus()} bind:value={digits} required maxlength="20" autocomplete="one-time-code" spellcheck="false"><span class="hint">{t('phone_code_hint')}</span></label>{/if}
    {#if app.setup}<p class="hint">{t('password_hint')}</p>{/if}
    {#if error || refused}<p class="error" role="alert">{error || refused}</p>{/if}
    <div class="buttons"><button class="btn main" disabled={busy}>{app.setup ? t('create') : t('login')}</button>
      {#if app.sso}<a class="btn" href="/api/sso/start">{t('enter_with', app.sso)}</a>{/if}
      {#if app.passkeys && possible}<button type="button" class="btn" disabled={busy} onclick={passkey}>{t('use_passkey')}</button>{/if}
      {#if app.setup}<button type="button" class="btn" disabled={busy} onclick={() => { restoring = true; error = ''; }}>{t('have_copy')}</button>{/if}</div>
  </form>
  {/if}
</div>
