<script>
  import { app, can, t } from '../lib/app.svelte.js';
  import Logo from '../lib/Logo.svelte';
  let { onfind, onlogout, urgent } = $props();
</script>

<div class="grid">
  <div class="top"><Logo size={76} /><div><h1>{app.project}</h1>{#if app.environment}<p>{app.environment}</p>{/if}<p class="low">V: {app.version}, {app.user}</p></div></div>
  <button onclick={onfind}>{t('find')}</button>
  {#each ['vulnerabilities', 'reports', 'snapshots', 'policies', 'integrations', 'keys', 'settings'].filter((x) => can('admin') || !['integrations', 'keys'].includes(x)) as page}
    <a href="#/{page}">{t(page)}{#if page === 'settings' && app.newer}<span class="error">{t('new_one', app.newer)}</span>{:else if page === 'vulnerabilities' && urgent}<span class="error">{t('hosts_n', urgent)}</span>{/if}</a>
  {/each}
  <button onclick={onlogout}>{t('logout')}</button>
  <a href="{app.url}/blob/main/LICENSE" target="_blank" rel="noreferrer" class="low">{t('license', app.license)}</a>
</div>

<style>
  .top{display:flex;align-items:center;gap:14px;padding:22px 18px}
  h1{text-transform:capitalize;font-size:32px;letter-spacing:-.02em}
  a,button{display:flex;justify-content:space-between;align-items:center;width:100%;min-height:54px;padding:0 18px;border-top:1px solid var(--line)}
  button:last-child{border-bottom:1px solid var(--line)}
</style>
