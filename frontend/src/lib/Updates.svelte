<script>
  // New versions of the application. What replaces the container runs outside it.
  import { api, app, t, tr, when } from './app.svelte.js';
  import Dialog from './Dialog.svelte';
  import Icon from './Icon.svelte';
  import Time from './Time.svelte';
  let data = $state(null), error = $state(''), busy = $state(false), asking = $state(false), looking = $state(false), since = $state(0), saved = $state(false);
  const name = app.project[0].toUpperCase() + app.project.slice(1);
  const load = async () => { data = await api('GET', '/updates'); };
  async function act(action) {
    error = ''; busy = true; saved = false;
    try { await action(); } catch (e) { error = e.text; }
    busy = false;
  }
  act(load);
  const save = () => act(async () => {
    const { check, auto, time } = $state.snapshot(data);
    await api('PUT', '/updates', { check, auto, time, timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC' });
    saved = true;
  });
  // It usually answers at once: the pause lets the person see that it did look.
  const look = () => act(async () => {
    looking = true;
    try { [data] = await Promise.all([api('POST', '/updates/check'), new Promise((done) => setTimeout(done, 900))]); app.newer = data.newer; } finally { looking = false; }
  });
  const updated = $derived(data?.checked && !data.newer && !data.error);
  // While it changes, the application stops answering for a moment. That is not an error.
  $effect(() => {
    if (!since && !data?.requested) return;
    const timer = setInterval(async () => {
      try {
        const now = await api('GET', '/updates');
        if (now.current !== data.current) location.reload();
        else if (now.last && now.last.time * 1000 > since || !since && !now.requested) { data = now; since = 0; }
      } catch { /* not back yet */ }
    }, 3000);
    return () => clearInterval(timer);
  });
</script>

<h2>{t('versions', name)}</h2>
{#if data}
  <p class="now" role="status" class:good={!looking && updated} class:error={!looking && !since && data.newer}>{#if looking || since || data.requested}<span class="turning"></span>{:else if updated}<Icon status="ok" />{/if}
    {since || data.requested ? t('updating_app') : looking ? t('looking') : data.newer ? t('new_version', data.newer, data.current) : updated ? t('app_up_to_date', data.current) : t('this_version', data.current)}
    {#if data.newer && !looking}<a href="{data.url}/releases/tag/v{data.newer}" target="_blank" rel="noreferrer">{t('what_is_new')}</a>{/if}</p>
  {#if data.last && !data.last.ok && !since}<p class="error">{t('last_failed', data.last.version, when(data.last.time))} {tr(data.last.reason)}</p>{/if}
  {#if data.error}<p class="error">{tr(data.error)}</p>{/if}
  {#if !data.updater && !since}<p class="hint">{t('no_updater')}</p><code class="code">docker compose pull && docker compose up -d</code>{/if}
  <div class="buttons">
    {#if data.newer && data.updater}<button class="btn main" disabled={busy || !!since || data.requested} onclick={() => (asking = true)}>{t('update_app')}</button>{/if}
    <button class="btn" disabled={busy || !!since} onclick={look}>{t('look_for_version')}</button>
    {#if data.checked}<span class="low">{t('looked', when(data.checked))}</span>{/if}
  </div>
  <label class="check"><input type="checkbox" bind:checked={data.check} onchange={save}>{t('check_daily')}</label>
  <p class="hint">{t('check_hint')}</p>
  <label class="check"><input type="checkbox" bind:checked={data.auto} disabled={!data.updater && !data.auto} onchange={save}>{t('auto_update')}</label>
  <p class="hint">{t('auto_hint')}</p>
  {#if data.auto}<div><span class="mid">{t('hour')}</span> <Time bind:value={data.time} /> <button class="btn" disabled={busy} onclick={save}>{t('save')}</button></div>{/if}
  {#if saved}<p class="good" role="status">{t('saved')}</p>{/if}
{/if}
{#if error}<p class="error" role="alert">{error}</p>{/if}
{#if asking}
  <Dialog title={t('update_app_title', name, data.newer)} text={t('update_app_text')} action={t('update_app')}
    onconfirm={async () => { await api('POST', '/updates/start'); since = Date.now(); }} onclose={() => (asking = false)} />
{/if}

<style>
  a{text-decoration:underline}
  .now{display:flex;flex-wrap:wrap;align-items:center;gap:4px 8px}.good,.now.error{font-weight:600}
  .turning{width:14px;height:14px;border:2px solid var(--line);border-top-color:var(--ink);border-radius:50%;animation:turn .7s linear infinite}
  @keyframes turn{to{transform:rotate(360deg)}}
  @media(prefers-reduced-motion:reduce){.turning{animation-duration:3s}}
</style>
