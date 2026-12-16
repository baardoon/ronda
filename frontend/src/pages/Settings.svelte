<script>
  import { api, app, can, getClock, setClock, setTheme, t, theme, languages } from '../lib/app.svelte.js';
  import SecondFactor from '../lib/SecondFactor.svelte';
  import Passkeys from '../lib/Passkeys.svelte';
  import Backup from '../lib/Backup.svelte';
  import Domain from '../lib/Domain.svelte';
  import ApiKeys from '../lib/ApiKeys.svelte';
  import Company from '../lib/Company.svelte';
  import People from '../lib/People.svelte';
  import Trail from '../lib/Trail.svelte';
  import Updates from '../lib/Updates.svelte';
  import Notifications from '../lib/Notifications.svelte';
  let { tab = 'general' } = $props();
  const tabs = can('admin') ? ['general', 'notices', 'security', 'access', 'system', 'activity'] : ['general', 'security'];
  const at = $derived(tabs.includes(tab) ? tab : 'general');
  let limits = $state(null), note = $state({}), chosen = $state(theme());
  let current = $state(''), password = $state(''), place = $state(app.environment);
  async function load() {
    if (!can('admin')) return;
    try { limits = await api('GET', '/settings'); } catch (e) { note = { text: e.text }; }
  }
  load();
  async function act(where, action) {
    try { await action(); note = { where, ok: true, text: t('saved') }; } catch (e) { note = { where, text: e.text }; }
  }
  const saveLimits = (e) => { e.preventDefault(); act('runs', () => api('PUT', '/settings', $state.snapshot(limits))); };
  const savePlace = (e) => { e.preventDefault(); act('place', async () => { await api('PUT', '/environment', { name: place }); app.environment = place = place.trim(); }); };
  const savePassword = (e) => { e.preventDefault(); act('password', async () => { await api('PUT', '/password', { current, password }); current = password = ''; }); };
</script>

{#snippet message(where)}{#if note.where === where}<span class={note.ok ? 'good' : 'error'} role="status">{note.text}</span>{/if}{/snippet}

<div class="bar"><p><span>{t('settings')}</span></p></div>
<div class="head"><nav class="tabs" aria-label={t('settings')}>
  {#each tabs as name}<a href="#/settings/{name}" {@attach (node) => { if (at === name) node.scrollIntoView({ block: 'nearest', inline: 'center' }); }} aria-current={at === name ? 'page' : undefined}>{t('set_' + name)}{#if name === 'system' && app.newer}<i>1</i>{/if}</a>{/each}
</nav></div>
{#if note.text && !note.where}<p class="none error" role="alert">{note.text}</p>{/if}
{#if at === 'activity'}
    <Trail />
{:else}
<div class="page">
  <div class="set" class:pair={!app.phone}>
    {#if at === 'general'}
    <section>
      <h2>{t('appearance')}</h2>
      <label><span>{t('language')}</span><select value={app.language} onchange={(e) => { app.language = e.target.value; api('PUT', '/profile', { language: app.language }).catch(() => {}); }}>
        {#each Object.entries(languages) as [code, name]}<option value={code}>{name}</option>{/each}</select></label>
      <label><span>{t('theme')}</span><select bind:value={chosen} onchange={() => setTheme(chosen)}>
        {#each ['auto', 'light', 'dark'] as x}<option value={x}>{t('theme_' + x)}</option>{/each}</select></label>
      <label><span>{t('clock')}</span><select value={getClock()} onchange={(e) => setClock(e.target.value)}>
        {#each ['auto', '24', '12'] as x}<option value={x}>{t('clock_' + x)}</option>{/each}</select></label>
    </section>
    {#if can('admin')}
    <section><form class="form" onsubmit={savePlace}>
      <h2>{t('environment')}</h2>
      <label><span>{t('environment_name')}</span><input bind:value={place} maxlength="24" autocomplete="off" list="places" placeholder={t('environment_none')}><datalist id="places"><option value={t('environment_pre')}></option><option value={t('environment_test')}></option></datalist><span class="hint">{t('environment_hint')}</span></label>
      <div class="buttons"><button class="btn">{t('save')}</button>{@render message('place')}</div>
    </form></section>
    {/if}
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
    {:else if at === 'notices'}
    <section><Notifications /></section>
    {:else if at === 'access'}
    <section><People /></section>
    <section><Company /></section>
    <section><ApiKeys /></section>
    {:else if at === 'security' && app.external}
    <section><h2>{app.user}</h2><p class="mid">{t('e_managed_elsewhere')}</p></section>
    {:else if at === 'security'}
    <section><form class="form" onsubmit={savePassword}>
      <h2>{t('change_password')}</h2>
      <input type="text" autocomplete="username" value={app.user} hidden readonly>
      <label><span>{t('current_password')}</span><input type="password" required autocomplete="current-password" bind:value={current}></label>
      <label><span>{t('new_password')}</span><input type="password" required minlength="10" autocomplete="new-password" bind:value={password}><span class="hint">{t('password_hint')}</span></label>
      <div class="buttons"><button class="btn">{t('save')}</button>{@render message('password')}</div>
    </form></section>
    <section><SecondFactor /></section>
    <section><Passkeys /></section>
    {:else}
    <section><Updates /></section>
    <section><Domain /></section>
    <section><Backup /></section>
    {/if}
  </div>
</div>
{/if}

<style>
  .head{padding:10px 18px 0}
  .tabs a{flex:none;display:flex;align-items:center;gap:6px;height:26px;padding:0 8px;border-radius:5px;color:var(--mid)}.tabs a:hover{background:var(--hover)}.tabs a[aria-current]{background:var(--sel);color:var(--ink)}
  .tabs i{min-width:16px;padding:0 4px;border-radius:8px;background:var(--bad);color:var(--bg);font-size:11px;line-height:16px;font-weight:600;font-style:normal;text-align:center}
  /* What it is on the left, what can be changed on the right. */
  .set{max-width:860px}
  .set>:global(section){display:grid;gap:14px 40px;padding:26px 0;border-top:1px solid var(--line)}.set>:global(section:first-child){border:0;padding-top:4px}
  .set :global(.form){max-width:none;gap:14px 40px}.set :global(h2){font-size:14px}.set :global(label.check + .hint){margin-top:-8px}
  .pair>:global(section){grid-template-columns:200px minmax(0,1fr)}
  .pair>:global(section>form:has(>h2)){grid-column:1/-1;grid-template-columns:subgrid}
  .pair :global(:is(section,form)>h2){grid-column:1;grid-row:1}
  .pair>:global(section>:not(h2,form:has(>h2),dialog)),.pair>:global(section>form:has(>h2)>:not(h2)){grid-column:2}
  :global(.touch) .tabs a{height:40px;padding:0 12px}
</style>
