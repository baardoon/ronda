<script>
  import { api, app, getClock, setClock, setTheme, t, theme, when, who, languages } from '../lib/app.svelte.js';
  import { texts } from '../lib/i18n.js';
  import SecondFactor from '../lib/SecondFactor.svelte';
  import Passkeys from '../lib/Passkeys.svelte';
  import Backup from '../lib/Backup.svelte';
  import Domain from '../lib/Domain.svelte';
  import Updates from '../lib/Updates.svelte';
  import Notifications from '../lib/Notifications.svelte';
  let limits = $state(null), audit = $state([]), note = $state({}), chosen = $state(theme());
  let current = $state(''), password = $state('');
  async function load() {
    try { [limits, audit] = await Promise.all([api('GET', '/settings'), api('GET', '/audit')]); } catch (e) { note = { text: e.text }; }
  }
  load();
  async function act(where, action) {
    try { await action(); note = { where, ok: true, text: t('saved') }; audit = await api('GET', '/audit'); } catch (e) { note = { where, text: e.text }; }
  }
  const saveLimits = (e) => { e.preventDefault(); act('runs', () => api('PUT', '/settings', $state.snapshot(limits))); };
  const savePassword = (e) => { e.preventDefault(); act('password', async () => { await api('PUT', '/password', { current, password }); current = password = ''; }); };
</script>

{#snippet message(where)}{#if note.where === where}<span class={note.ok ? 'good' : 'error'} role="status">{note.text}</span>{/if}{/snippet}

<div class="bar"><p><span>{t('settings')}</span></p></div>
<div class="page">
  <div class="form">
    {#if limits}
      <section><form class="form" onsubmit={saveLimits}>
        <h2>{t('set_runs')}</h2>
        <label><span>{t('parallel')}</span><input type="number" min="1" max="50" required bind:value={limits.parallel}></label>
        <label><span>{t('max_failures')}</span><input type="number" min="0" max="1000" required bind:value={limits.max_consecutive_failures}></label>
        <label><span>{t('timeout')}</span><input type="number" min="60" max="86400" required bind:value={limits.step_timeout}></label>
        <label><span>{t('snapshot_days')}</span><input type="number" min="0" max="365" required bind:value={limits.snapshot_days}></label>
        <div class="buttons"><button class="btn">{t('save')}</button>{@render message('runs')}</div>
      </form></section>
    {/if}
    <section class="form"><Updates /></section>
    <section class="form"><Domain /></section>
    <section><Notifications /></section>
    <section><Backup /></section>
    <section>
      <h2>{t('appearance')}</h2>
      <label><span>{t('language')}</span><select value={app.language} onchange={(e) => { app.language = e.target.value; api('PUT', '/profile', { language: app.language }).catch(() => {}); }}>
        {#each Object.entries(languages) as [code, name]}<option value={code}>{name}</option>{/each}</select></label>
      <label><span>{t('theme')}</span><select bind:value={chosen} onchange={() => setTheme(chosen)}>
        {#each ['auto', 'light', 'dark'] as x}<option value={x}>{t('theme_' + x)}</option>{/each}</select></label>
      <label><span>{t('clock')}</span><select value={getClock()} onchange={(e) => setClock(e.target.value)}>
        {#each ['auto', '24', '12'] as x}<option value={x}>{t('clock_' + x)}</option>{/each}</select></label>
    </section>
    <section><form class="form" onsubmit={savePassword}>
      <h2>{t('change_password')}</h2>
      <input type="text" autocomplete="username" value={app.user} hidden readonly>
      <label><span>{t('current_password')}</span><input type="password" required autocomplete="current-password" bind:value={current}></label>
      <label><span>{t('new_password')}</span><input type="password" required minlength="10" autocomplete="new-password" bind:value={password}><span class="hint">{t('password_hint')}</span></label>
      <div class="buttons"><button class="btn">{t('save')}</button>{@render message('password')}</div>
    </form></section>
    <section><SecondFactor /></section>
    <section><Passkeys /></section>
    <section>
      <h2>{t('activity')}</h2>
      <div>{#each audit as entry (entry.id)}<p class="entry"><span class="low">{when(entry.time)}</span><span>{texts['a_' + entry.action] ? t('a_' + entry.action) : entry.action}</span><span class="mid">{who(entry.user)}{entry.target && ', ' + entry.target}</span></p>{/each}</div>
    </section>
  </div>
</div>

<style>.entry{display:grid;grid-template-columns:110px 150px minmax(0,1fr);gap:10px;padding:5px 0;overflow-wrap:anywhere}:global(.phone) .entry{grid-template-columns:minmax(0,1fr) auto;gap:0 10px}:global(.phone) .entry span:first-child{grid-column:2;grid-row:1}:global(.phone) .entry span:last-child{grid-column:1/-1}.form form{max-width:none}</style>
