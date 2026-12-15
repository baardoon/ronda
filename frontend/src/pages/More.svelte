<script>
  import { app, t } from '../lib/app.svelte.js';
  import Logo from '../lib/Logo.svelte';
  let { onfind, onlogout } = $props();
</script>

<div class="grid">
  <div class="top"><Logo size={56} /><div><h1>{app.project}</h1><p class="low">{app.version}, {app.user}</p></div></div>
  <button onclick={onfind}>{t('find')}</button>
  {#each ['policies', 'integrations', 'keys', 'settings'] as page}
    <a href="#/{page}">{t(page)}{#if page === 'settings' && app.newer}<span class="error">{t('new_one', app.newer)}</span>{/if}</a>
  {/each}
  <button onclick={onlogout}>{t('logout')}</button>
</div>

<style>
  .top{display:flex;align-items:center;gap:14px;padding:22px 18px}
  h1{text-transform:capitalize;font-size:24px}
  a,button{display:flex;justify-content:space-between;align-items:center;width:100%;min-height:54px;padding:0 18px;border-top:1px solid var(--line)}
  button:last-child{border-bottom:1px solid var(--line)}
</style>
