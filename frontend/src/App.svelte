<script>
  import { api, app, can, loadSession, refresh, t } from './lib/app.svelte.js';
  import Activity from './lib/Activity.svelte';
  import Dialog from './lib/Dialog.svelte';
  import Logo from './lib/Logo.svelte';
  import Palette from './lib/Palette.svelte';
  import TouchNav from './lib/TouchNav.svelte';
  import Gate from './pages/Gate.svelte';
  import HostForm from './pages/HostForm.svelte';
  import Hosts from './pages/Hosts.svelte';
  import Import from './pages/Import.svelte';
  import Integrations from './pages/Integrations.svelte';
  import Invitation from './pages/Invitation.svelte';
  import Keys from './pages/Keys.svelte';
  import SecondFactor from './lib/SecondFactor.svelte';
  import More from './pages/More.svelte';
  import Playbooks from './pages/Playbooks.svelte';
  import Policies from './pages/Policies.svelte';
  import Run from './pages/Run.svelte';
  import Runs from './pages/Runs.svelte';
  import Reports from './pages/Reports.svelte';
  import Schedules from './pages/Schedules.svelte';
  import Settings from './pages/Settings.svelte';
  import Snapshots from './pages/Snapshots.svelte';
  import Vulnerabilities from './pages/Vulnerabilities.svelte';
  import { serious } from './lib/risk.js';

  let palette = $state(false), error = $state('');
  const parts = $derived(app.path.split('/').slice(1));
  const pending = $derived((app.hosts ?? []).filter((h) => h.packages?.length).length);
  const urgent = $derived((app.hosts ?? []).filter((h) => serious(h.risk)).length);
  const running = $derived(app.runs.filter((r) => r.status === 'running').length);

  async function begin() {
    error = '';
    try { await loadSession(); } catch (e) { error = e.text; setTimeout(begin, 3000); }
  }
  begin();
  // Runs update their own page at once; this keeps the counters and lists honest.
  let beat = 0;
  setInterval(() => { if (app.user && !app.held_back && !document.hidden && (running || ++beat % 4 === 0)) refresh().catch(() => {}); }, 2500);

  $effect(() => { document.title = (app.environment && app.environment + ' · ') + (app.project && app.project[0].toUpperCase() + app.project.slice(1)); });
  $effect(() => { document.documentElement.classList.toggle('marked', !!app.environment); });
  $effect(() => { document.documentElement.lang = app.language; });
  async function logout() {
    await api('POST', '/logout').catch(() => {});
    app.user = app.hosts = null;
    loadSession().catch(() => {});
  }
  function keys(e) {
    if (app.user && !app.held_back && (e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); palette = true; }
  }
  const at = (page) => (parts[0] === page ? 'page' : undefined);
</script>

<svelte:window onkeydown={keys} />

{#if app.environment}<div class="band" role="note">{app.environment}</div>{/if}
{#if !app.ready}
  <div class="gate"><p class="mid">{error || t('loading')}</p></div>
{:else if parts[0] === 'invitation' && parts[1]}
  <Invitation token={parts[1]} />
{:else if !app.user}
  <Gate />
{:else if app.held_back}
  <div class="gate"><div class="held"><Logo size={76} /><p>{t('held_back')}</p><SecondFactor /><div class="buttons"><button class="btn" onclick={logout}>{t('logout')}</button></div></div></div>
{:else}
  <div class="shell">
    {#if app.touch}<TouchNav page={parts[0]} {pending} {running} {urgent} />{:else}<nav class="nav">
      <b><Logo size={48} busy={running > 0} /><span>{app.project}{#if app.environment}<small>{app.environment}</small>{/if}</span></b>
      <a href="#/hosts" aria-current={at('hosts')}>{t('hosts')}<i>{pending || ''}</i></a>
      <a href="#/runs" aria-current={at('runs')}>{t('runs')}<i>{running || ''}</i></a>
      <a href="#/vulnerabilities" aria-current={at('vulnerabilities')}>{t('vulnerabilities')}<i class="alert">{urgent || ''}</i></a>
      <a href="#/reports" aria-current={at('reports')}>{t('reports')}</a>
      <a href="#/snapshots" aria-current={at('snapshots')}>{t('snapshots')}</a>
      <a href="#/schedules" aria-current={at('schedules')}>{t('schedules')}</a>
      {#if can('operator')}<a href="#/playbooks" aria-current={at('playbooks')}>{t('playbooks')}</a>{/if}
      <a href="#/policies" aria-current={at('policies')}>{t('policies')}</a>
      {#if can('admin')}<a href="#/integrations" aria-current={at('integrations')}>{t('integrations')}</a>
      <a href="#/keys" aria-current={at('keys')}>{t('keys')}</a>{/if}
      <a href="#/settings" aria-current={at('settings')}>{t('settings')}<i class="alert">{app.newer ? 1 : ''}</i></a>
      <Activity />
      <button class="end" onclick={logout}>{t('logout')}<i>{app.user}</i></button>
      <p class="about">V: {app.version}<a href="{app.url}/blob/main/LICENSE" target="_blank" rel="noreferrer">{t('license', app.license)}</a></p>
    </nav>{/if}
    <main>
      {#if parts[0] === 'runs' && parts[1]}
        {#key parts[1]}<Run id={parts[1]} onfind={() => (palette = true)} />{/key}
      {:else if parts[0] === 'runs'}<Runs />
      {:else if parts[0] === 'keys' && can('admin')}<Keys />
      {:else if parts[0] === 'schedules'}<Schedules />
      {:else if parts[0] === 'snapshots'}<Snapshots />
      {:else if parts[0] === 'vulnerabilities'}<Vulnerabilities />
      {:else if parts[0] === 'reports'}<Reports />
      {:else if parts[0] === 'playbooks' && can('operator')}<Playbooks />
      {:else if parts[0] === 'policies'}<Policies />
      {:else if parts[0] === 'integrations' && can('admin')}<Integrations />
      {:else if parts[0] === 'settings'}<Settings tab={parts[1]} />
      {:else if parts[0] === 'more'}<More {urgent} onfind={() => (palette = true)} onlogout={logout} />
      {:else if parts[1] === 'new' && can('admin')}<HostForm />
      {:else if parts[1] === 'import' && can('admin')}<Import />
      {:else if parts[2] === 'edit' && can('admin')}{#key parts[1]}<HostForm id={+parts[1]} />{/key}
      {:else}<Hosts selected={+parts[1] || null} onfind={() => (palette = true)} />{/if}
    </main>
  </div>
  {#if app.confirming}{@const c = app.confirming}{#key c}<Dialog title={c.title} text={c.text} warning={c.warning} action={c.action} onconfirm={c.run} onclose={() => { if (app.confirming === c) app.confirming = null; }} />{/key}{/if}
  {#if palette}<Palette onclose={() => (palette = false)} />{/if}
{/if}

<style>.held{display:grid;gap:16px;width:min(360px,100%)}</style>
