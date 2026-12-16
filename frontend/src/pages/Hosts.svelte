<script>
  import { api, app, go, refresh, start, t, when, tr } from '../lib/app.svelte.js';
  import Dialog from '../lib/Dialog.svelte';
  import Icon from '../lib/Icon.svelte';
  import History from '../lib/History.svelte';
  import System from '../lib/System.svelte';
  import Packages from '../lib/Packages.svelte';
  import Rollback from '../lib/Rollback.svelte';
  let { selected, onfind } = $props();
  let filter = $state('all'), marked = $state([]), asking = $state(null), deleting = $state(false), returning = $state(null), dropping = $state(null), policies = $state([]);
  api('GET', '/policies').then((p) => (policies = p), () => {});
  let tagging = $state(false), tag = $state(''), removing = $state(false);
  const known = $derived([...new Set((removing ? chosen : hosts).flatMap((h) => h.tags))].sort());
  let error = $state(''), testing = $state(null);

  const hosts = $derived(app.hosts ?? []);
  const filters = { all: () => true, with_updates: (h) => h.packages?.length, with_failure: (h) => h.status === 'failed' };
  const shown = $derived(hosts.filter(filters[filter]));
  const host = $derived(hosts.find((h) => h.id === selected));
  const free = (h) => !h.busy;
  const updatable = (h) => !h.is_self && !h.busy;   // the one running this is only looked at
  const chosen = $derived(shown.filter((h) => marked.includes(h.id) && free(h)));
  const targets = $derived(chosen.length ? chosen : shown.filter(free));
  const updates = $derived((chosen.length ? chosen : shown).filter((h) => updatable(h) && (h.packages?.length || chosen.length)));
  const unchecked = $derived((asking ?? []).filter((h) => !h.checks.length).map((h) => h.name));

  const snapshots = (h) => policies.find((p) => p.id === (h.policy_id ?? 1))?.snapshot;
  const exposed = $derived((asking ?? []).filter((h) => !h.integration_id || snapshots(h) === 'never').map((h) => h.name));
  const warning = $derived([exposed.length && t('no_way_back', exposed.join(', ')), unchecked.length && t('no_checks', unchecked.join(', '))].filter(Boolean).join(' '));

  const status = (h) => (h.busy ? 'running' : h.status === 'failed' || h.status === 'offline' ? h.status : h.packages?.length ? 'waiting' : h.status);
  const label = (h) => h.busy ? t('s_running') : h.status === 'failed' ? t('s_failed') : h.status === 'offline' ? t(h.waiting ? 'off_waiting' : 's_offline') : h.packages == null ? t(h.status === 'ok' ? 's_ok' : 'unknown')
    : h.packages.length ? t('with_updates') : t('up_to_date');
  const security = (h) => h.packages?.filter((p) => p.security).length;
  async function act(action) { error = ''; try { await action(); } catch (e) { error = e.text; } }
  const toggle = (id) => (marked = marked.includes(id) ? marked.filter((x) => x !== id) : [...marked, id]);
  async function test(h) {
    testing = h.id;
    await act(async () => { await api('POST', `/hosts/${h.id}/test`); await refresh(); });
    testing = null;
  }
</script>

<div class="bar">
  <p><span>{t('hosts')}</span></p>
  <button class="btn find" onclick={onfind}>{t('find')}<kbd>Ctrl K</kbd></button>
  <a class="btn" href="#/hosts/new">{t('add_host')}</a>
</div>
{#if !app.hosts}<p class="none">{t('loading')}</p>
{:else if !hosts.length}
  <div class="page"><div class="form"><p class="mid">{t('no_hosts')}</p><div class="buttons"><a class="btn main" href="#/hosts/new">{t('add_host')}</a></div></div></div>
{:else}
  <div class="head">
    <div class="tools">
      <div class="tabs">
        {#each Object.keys(filters) as key}
          <button aria-pressed={filter === key} onclick={() => (filter = key)}>{t(key)}<span>{hosts.filter(filters[key]).length}</span></button>
        {/each}
      </div>
      <div class="buttons">
        {#if chosen.length}<span class="mid">{t('selected_n', chosen.length)}</span><button class="btn" onclick={() => { tag = ''; removing = false; tagging = true; }}>{t('tags')}</button>{/if}
        <button class="btn" disabled={!targets.length} onclick={() => act(() => start('search', targets.map((h) => h.id)))}>{t('search_updates')}</button>
        <button class="btn" disabled={!updates.length} onclick={() => (asking = updates)}>{t('update')}</button>
      </div>
    </div>
    {#if error}<p class="error" role="alert">{error}</p>{/if}
  </div>
  <div class="work" class:wide={!host}>
    <div class="grid">
      <div class="row cols">
        <span><input type="checkbox" aria-label={t('select_all')} checked={shown.length > 0 && shown.every((h) => marked.includes(h.id))}
          onchange={(e) => (marked = e.target.checked ? shown.map((h) => h.id) : [])}></span>
        <span>{t('name')}</span><span>{t('status')}</span><span>{t('pending')}</span><span class="extra">{t('checked')}</span><span class="extra">{t('updated')}</span>
      </div>
      {#each [false, true] as critical}
        {@const group = shown.filter((h) => h.critical === critical)}
        {#if group.length && critical}<div class="group">{t('critical')}<span>{t('critical_hint')}</span></div>{/if}
        {#each group as h (h.id)}
          <div class="row host" class:sel={h.id === selected}>
            <span><input type="checkbox" aria-label={t('select', h.name)} checked={marked.includes(h.id)} onchange={() => toggle(h.id)}></span>
            <a href="#/hosts/{h.id}"><System host={h} /><span class="name">{h.name}</span>{#each h.tags as tag}<span class="low tag">{tag}</span>{/each}</a>
            <span class="state {status(h)}"><Icon status={status(h)} />{label(h)}</span>
            <span>{#if h.packages?.length}{h.packages.length}{#if security(h)}<span class="low">, {t('security_n', security(h))}</span>{/if}{:else}<span class="low none-yet">—</span>{/if}</span>
            <span class="low extra">{when(h.checked)}</span><span class="low extra">{when(h.updated)}</span>
          </div>
        {/each}
      {/each}
      {#if !shown.length}<p class="none">{t('none_match')}</p>{/if}
    </div>
    {#if host}
      <section class="det" aria-label={host.name}>
        <div class="dh">
          <h2><span class="state {status(host)}"><Icon status={status(host)} /></span>{host.name}<button class="close" onclick={() => go('/hosts')}>{t('close')}</button></h2>
          <p>{host.user}@{host.address}{host.port === 22 ? '' : ':' + host.port}</p>
          <p class="os"><System {host} size={18} />{host.os.name || (host.system === 'windows' ? 'Windows Server' : 'Linux')}</p>
          {#if host.is_self}<p>{t('self')}</p>{/if}
          {#if testing === host.id}<p>{t('testing')}</p>
          {:else if host.message}<p class:error={host.status === 'failed'}>{tr(host.message)}</p>{/if}
          {#if host.waiting}<p>{t('waiting_' + host.waiting.kind)}{#if host.waiting.until} {t('waiting_until', when(host.waiting.until))}{/if} <button class="link" onclick={() => act(async () => { await api('DELETE', `/hosts/${host.id}/waiting`); await refresh(); })}>{t('cancel_it')}</button></p>{/if}
          {#if host.reboot}<p>{t('reboot_needed')}</p>{/if}
          <div class="act">
            {#if free(host)}
              {#if host.packages?.length && updatable(host)}<button class="btn" onclick={() => (asking = [host])}>{t('update')}</button>{/if}
              <button class="btn" onclick={() => act(() => start('search', [host.id]))}>{t('search_updates')}</button>
            {/if}
            <button class="btn" disabled={host.busy || testing} onclick={() => test(host)}>{t('test')}</button>
            <a class="btn" href="#/hosts/{host.id}/edit">{t('edit')}</a>
            <button class="btn red" disabled={host.busy} onclick={() => (deleting = true)}>{t('delete')}</button>
          </div>
        </div>
        <div class="body">
          {#each host.snapshots as s (s.id)}
            <div class="snap"><span>{t('snapshot_of', when(s.created))}{#if s.error}<br><span class="error">{tr(s.error)}</span>{/if}</span>
              <button class="btn" disabled={!updatable(host)} onclick={() => (returning = s)}>{t('go_back')}</button>
              <button class="btn" disabled={host.busy} onclick={() => (dropping = s)}>{t('delete')}</button></div>
          {/each}
          {#if host.packages?.length}<p class="sub">{t('packages_n', host.packages.length)}</p><Packages packages={host.packages} />
          {:else}<p class="sub">{host.packages ? t('nothing_pending') : t('not_searched')}</p>{/if}
          {#if host.left_out.length}<p class="sub">{t('left_out', host.left_out.join(', '))}</p>{/if}
          {#key host.id}<History {host} />{/key}
        </div>
      </section>
    {/if}
  </div>
{/if}
{#if asking}
  <Dialog title={asking.length === 1 ? t('confirm_update_1', asking[0].name) : t('confirm_update', asking.length)} text={t('confirm_text')}
    {warning} action={t('update')}
    onconfirm={() => start('update', asking.map((h) => h.id))} onclose={() => (asking = null)} />
{/if}
{#if tagging}
  <Dialog title={t('tag_hosts', chosen.length)} text={chosen.map((h) => h.name).join(', ')} action={t(removing ? 'remove' : 'add')} ready={!!tag.trim() && !tag.includes(',')}
    onconfirm={async () => { await api('POST', '/hosts/tags', { hosts: chosen.map((h) => h.id), [removing ? 'remove' : 'add']: [tag.trim()] }); await refresh(); }} onclose={() => (tagging = false)}>
    <div class="tabs">{#each [false, true] as x}<button aria-pressed={removing === x} onclick={() => { removing = x; tag = ''; }}>{t(x ? 'remove' : 'add')}</button>{/each}</div>
    {#if removing}<label><span>{t('tag')}</span><select bind:value={tag}><option value=""></option>{#each known as x}<option>{x}</option>{/each}</select></label>
    {:else}<label><span>{t('tag')}</span><input bind:value={tag} maxlength="32" list="known-tags" autocomplete="off"><datalist id="known-tags">{#each known as x}<option value={x}></option>{/each}</datalist></label>{/if}
  </Dialog>
{/if}
{#if deleting && host}
  <Dialog title={t('confirm_delete', host.name)} text={t('delete_text')} action={t('delete')} danger
    onconfirm={async () => { await api('DELETE', `/hosts/${host.id}`); go('/hosts'); await refresh(); }} onclose={() => (deleting = false)} />
{/if}
{#if returning && host}<Rollback {host} snapshot={returning} onclose={() => (returning = null)} />{/if}
{#if dropping}
  <Dialog title={t('confirm_drop')} text={t('drop_text')} action={t('delete')} danger
    onconfirm={async () => { try { await api('DELETE', '/snapshots/' + dropping.id); } finally { await refresh(); } }} onclose={() => (dropping = null)} />
{/if}

<style>
  .link{text-decoration:underline}
  .snap{display:grid;grid-template-columns:minmax(0,1fr) auto auto;gap:6px;align-items:center;padding:8px 18px;border-bottom:1px solid var(--line)}
  .head{padding-top:10px}
  .tools{display:flex;flex-wrap:wrap;justify-content:space-between;gap:0 12px;align-items:flex-start;padding-inline-start:8px}
  .tools .buttons{padding-bottom:8px}
  .row{grid-template-columns:28px minmax(110px,1.6fr) minmax(156px,1fr) minmax(100px,1fr) minmax(0,.8fr) minmax(0,.8fr)}
  .row>span:first-child{text-overflow:clip;padding:0}
  .tag{margin-inline-start:8px}.name{margin-inline-start:9px;overflow:hidden;text-overflow:ellipsis}.os{display:flex;align-items:center;gap:7px}
  .row a{align-self:stretch;display:flex;align-items:center}
  :global(.touch) .row{grid-template-columns:44px minmax(110px,1.6fr) minmax(170px,1fr) minmax(90px,1fr) minmax(0,.8fr)}
  :global(.touch) .row>span:last-child{display:none}
  :global(.touch) .row>span:first-child{display:grid;align-items:center}
  :global(.touch) .row a{font-weight:500}
  :global(.phone) .tools{display:block;padding:0 0 0 8px}
  :global(.phone) .tools .buttons{margin-inline-start:-8px}:global(.phone) .tools .buttons .btn{flex:1 1 auto}:global(.phone) .tools .buttons>span{flex:1 0 100%}
  :global(.phone) .row.cols{display:none}
  :global(.phone) .row.host{grid-template-columns:44px minmax(0,1fr) auto;padding-block:8px;gap:0 2px}
  :global(.phone) .host>span:first-child{grid-row:1/span 2;align-self:center}
  :global(.phone) .host a{grid-column:2/-1;font-size:16px;min-height:28px}
  :global(.phone) .host .state{grid-column:2;color:var(--mid)}
  :global(.phone) .extra,:global(.phone) .none-yet{display:none}
</style>
