<script>
  import { api, app, loadSession, t } from './app.svelte.js';
  let step = $state(''), password = $state(''), code = $state(''), made = $state(null), recovery = $state([]), error = $state(''), busy = $state(false);
  async function act(action) {
    error = ''; busy = true;
    try { await action(); } catch (e) { error = e.text ?? String(e); }
    busy = false;
  }
  const start = (e) => { e.preventDefault(); act(async () => { made = await api('POST', '/second-factor/start', { password }); password = ''; step = 'scan'; }); };
  const confirm = (e) => { e.preventDefault(); act(async () => { recovery = (await api('POST', '/second-factor', { code })).recovery; code = ''; made = null; step = 'keep'; await loadSession(); }); };
  const remove = (e) => { e.preventDefault(); act(async () => { await api('POST', '/second-factor/remove', { name: app.user, password, code }); password = code = step = ''; await loadSession(); }); };
</script>

{#snippet ask()}<label><span>{t('current_password')}</span><input type="password" required autocomplete="current-password" bind:value={password}></label>{/snippet}
{#snippet number(hint)}<label><span>{t('phone_code')}</span><input bind:value={code} required maxlength="20" inputmode={hint ? 'text' : 'numeric'} autocomplete="one-time-code" spellcheck="false">{#if hint}<span class="hint">{t('phone_code_hint')}</span>{/if}</label>{/snippet}
{#snippet cancel()}<button type="button" class="btn" onclick={() => { step = password = code = error = ''; made = null; }}>{t('cancel')}</button>{/snippet}

<h2>{t('second_factor')}</h2>
{#if step === 'keep'}
  <p>{t('keep_codes')}</p>
  <code class="code codes">{recovery.join('\n')}</code>
  <div class="buttons"><button class="btn main" onclick={() => { step = ''; recovery = []; }}>{t('kept_them')}</button></div>
{:else if step === 'scan'}
  <form class="form" onsubmit={confirm}>
    <p>{t('scan_code')}</p>
    <img src={made.image} alt="QR" width="200" height="200">
    <p class="hint">{t('or_type_it')}</p><code class="code">{made.secret}</code>
    {@render number(false)}
    <div class="buttons"><button class="btn main" disabled={busy}>{t('set_up')}</button>{@render cancel()}</div>
  </form>
{:else if step === 'start'}
  <form class="form" onsubmit={start}>{@render ask()}<div class="buttons"><button class="btn main" disabled={busy}>{t('set_up')}</button>{@render cancel()}</div></form>
{:else if step === 'remove'}
  <form class="form" onsubmit={remove}>{@render ask()}{@render number(true)}<div class="buttons"><button class="btn red" disabled={busy}>{t('turn_off')}</button>{@render cancel()}</div></form>
{:else if app.second_factor}
  <p class="mid">{t('factor_on', app.recovery_left)}</p>
  <div class="buttons"><button class="btn" onclick={() => (step = 'remove')}>{t('turn_off')}</button></div>
{:else}
  <p class="mid">{t('factor_off')}</p>
  <div class="buttons"><button class="btn" onclick={() => (step = 'start')}>{t('set_up')}</button></div>
{/if}
{#if error}<p class="error" role="alert">{error}</p>{/if}

<style>.codes{white-space:pre-line;columns:2}.form{max-width:none}img{background:#fff;border-radius:6px}</style>
