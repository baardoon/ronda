<script>
  import { api, app, can, confirmRun, go, refresh, start, t, when, tr } from '../lib/app.svelte.js';
  import Dialog from '../lib/Dialog.svelte';
  import Icon from '../lib/Icon.svelte';
  import History from '../lib/History.svelte';
  import System from '../lib/System.svelte';
  import Changes from '../lib/Changes.svelte';
  import Health from '../lib/Health.svelte';
  import { serious, weight, worst } from '../lib/risk.js';
  import Rollback from '../lib/Rollback.svelte';
  import { list, none, order } from '../lib/hostlist.svelte.js';
  import { names, systemOf } from '../lib/systems.js';
  let { selected, onfind } = $props();
  let marked = $state([]), asking = $state(null), deleting = $state(false), returning = $state(null), dropping = $state(null), policies = $state([]);
  api('GET', '/policies').then((p) => (policies = p), () => {});
  let tagging = $state(false), tag = $state(''), removing = $state(false);
  const known = $derived([...new Set((removing ? chosen : hosts).flatMap((h) => h.tags))].sort());
  let error = $state(''), testing = $state(null);

  const hosts = $derived(app.hosts ?? []);
  const filters = { all: () => true, with_updates: (h) => h.packages?.length, with_failure: (h) => h.status === 'failed',
    up_to_date: (h) => h.status === 'ok' && h.packages && !h.packages.length, s_offline: (h) => h.status === 'offline', to_reboot: (h) => h.reboot, urgent: (h) => serious(h.risk), attention: (h) => h.health.length };
  const age = (h) => Date.now() / 1000 - h.updated;
  const ages = { recently: (h) => h.updated && age(h) < 7 * 86400, long_ago: (h) => h.updated && age(h) > 30 * 86400, never_updated: (h) => !h.updated };
  const kinds = $derived([...new Set(hosts.map(systemOf))].map((id) => [id, names[id] ?? app.platforms.find((x) => x.id === id)?.name ?? hosts.find((h) => systemOf(h) === id).os.name ?? id]).sort((a, b) => a[1].localeCompare(b[1])));
  const tags = $derived([...new Set(hosts.flatMap((h) => h.tags))].sort());
  const words = $derived(list.text.toLowerCase().split(/\s+/).filter(Boolean));
  const within = $derived(hosts.filter((h) => words.every((w) => [h.name, h.address, h.os.name ?? '', ...h.tags].some((x) => x.toLowerCase().includes(w)))
    && (!list.system || systemOf(h) === list.system) && (!list.tag || h.tags.includes(list.tag)) && (!list.updated || ages[list.updated](h))));
  const filtered = $derived(!!(list.text || list.system || list.tag || list.updated));
  const ranks = ['failed', 'running', 'offline', 'waiting', 'unknown', 'ok'];
  const value = { name: () => 0, status: (h) => ranks.indexOf(status(h)), pending: (h) => h.packages?.length ?? null, risk: (h) => weight(h.risk), checked: (h) => h.checked, updated: (h) => h.updated };
  // What is not known goes last in both directions.
  const compare = (a, b) => { const [x, y] = [a, b].map(value[list.sort]); return (x == null) - (y == null) || (list.down ? y - x : x - y) || (list.sort === 'name' && list.down ? -1 : 1) * a.name.localeCompare(b.name, undefined, { numeric: true }); };
  const shown = $derived(within.filter(filters[list.state]).sort(compare));
  let more = $state(false);      // on a phone they are hidden until asked for
  const host = $derived(hosts.find((h) => h.id === selected));
  const free = (h) => !h.busy;
  const updatable = (h) => can('operator') && !h.is_self && !h.busy;   // the one running this is only looked at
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
  const needs = (h) => hosts.filter((x) => h.depends.includes(x.id)).map((x) => x.name);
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
  {#if can('admin')}<a class="btn" href="#/hosts/import">{t('import')}</a>
  <a class="btn" href="#/hosts/new">{t('add_host')}</a>{/if}
</div>
{#if !app.hosts}<p class="none">{t('loading')}</p>
{:else if !hosts.length}
  <div class="page"><div class="form">{#if !can('admin')}<p class="mid">{t('no_hosts_yours')}</p>{:else}<p class="mid">{t('no_hosts')}</p><div class="buttons"><a class="btn main" href="#/hosts/new">{t('add_host')}</a><a class="btn" href="#/hosts/import">{t('import_hosts')}</a></div>{/if}</div></div>
{:else}
  <div class="head">
    <div class="tools">
      <div class="tabs">
        {#each Object.keys(filters) as key}{@const n = within.filter(filters[key]).length}
          {#if n || list.state === key || ['all', 'with_updates', 'with_failure'].includes(key)}<button aria-pressed={list.state === key} onclick={() => (list.state = key)}>{t(key)}<span>{n}</span></button>{/if}
        {/each}
      </div>
      {#if can('operator')}<div class="buttons">
        {#if chosen.length}<span class="mid">{t('selected_n', chosen.length)}</span><button class="btn" disabled={!chosen.some(updatable)} onclick={() => confirmRun('reboot', chosen.filter(updatable))}>{t('reboot')}</button>{#if can('admin')}<button class="btn" onclick={() => { tag = ''; removing = false; tagging = true; }}>{t('tags')}</button>{/if}{/if}
        <button class="btn" disabled={!targets.length} onclick={() => act(() => start('search', targets.map((h) => h.id)))}>{t('search_updates')}</button>
        <button class="btn" disabled={!updates.length} onclick={() => (asking = updates)}>{t('update')}</button>
      </div>{/if}
    </div>
    <div class="filters">
      <input type="search" bind:value={list.text} placeholder={t('filter_hosts')} aria-label={t('filter_hosts')} autocomplete="off" spellcheck="false">
      {#if app.phone}<button class="btn" aria-expanded={more} onclick={() => (more = !more)}>{t('filters')}</button>{/if}
      {#if !app.phone || more}
        {#if kinds.length > 1 || list.system}<select bind:value={list.system} aria-label={t('system')}><option value="">{t('any_system')}</option>{#each kinds as [id, name]}<option value={id}>{name}</option>{/each}</select>{/if}
        {#if tags.length || list.tag}<select bind:value={list.tag} aria-label={t('tag')}><option value="">{t('any_tag')}</option>{#each tags as x}<option>{x}</option>{/each}</select>{/if}
        <select bind:value={list.updated} aria-label={t('updated')}><option value="">{t('any_time')}</option>{#each Object.keys(ages) as x}<option value={x}>{t(x)}</option>{/each}</select>
        {#if app.phone}<select value={list.sort} onchange={(e) => order(e.target.value)} aria-label={t('order_by')}>{#each Object.keys(value) as x}<option value={x}>{t('order_by')}: {t(x).toLowerCase()}</option>{/each}</select>
          <button class="btn" onclick={() => order(list.sort)}>{t(list.down ? 'downwards' : 'upwards')}</button>{/if}
      {/if}
      {#if filtered}<button class="link mid" onclick={() => Object.assign(list, none, { state: list.state })}>{t('clear_filters')}</button>{/if}
    </div>
    {#if error}<p class="error" role="alert">{error}</p>{/if}
  </div>
  <div class="work" class:wide={!host}>
    <div class="grid">
      <div class="row cols">
        <span><input type="checkbox" class:off={!can('operator')} aria-label={t('select_all')} checked={shown.length > 0 && shown.every((h) => marked.includes(h.id))}
          onchange={(e) => (marked = e.target.checked ? shown.map((h) => h.id) : [])}></span>
        {#each Object.keys(value) as by}<span class:extra={by === 'checked' || by === 'updated'} aria-sort={list.sort === by ? (list.down ? 'descending' : 'ascending') : undefined} role="columnheader"><button onclick={() => order(by)}>{t(by)}{#if list.sort === by}<svg width="9" height="9" viewBox="0 0 9 9" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><path d={list.down ? 'M1.500 3 4.500 6 7.500 3' : 'M1.500 6 4.500 3 7.500 6'} /></svg>{/if}</button></span>{/each}
      </div>
      {#each [false, true] as critical}
        {@const group = shown.filter((h) => h.critical === critical)}
        {#if group.length && critical}<div class="group">{t('critical')}<span>{t('critical_hint')}</span></div>{/if}
        {#each group as h (h.id)}
          <div class="row host" class:sel={h.id === selected}>
            <span><input type="checkbox" class:off={!can('operator')} aria-label={t('select', h.name)} checked={marked.includes(h.id)} onchange={() => toggle(h.id)}></span>
            <a href="#/hosts/{h.id}"><System host={h} /><span class="name">{h.name}</span>{#each h.tags as tag}<span class="low tag">{tag}</span>{/each}</a>
            <span class="state {status(h)}"><Icon status={status(h)} />{label(h)}</span>
            <span>{#if h.packages?.length}{h.packages.length}{#if security(h)}<span class="low">, {t('security_n', security(h))}</span>{/if}{:else}<span class="low none-yet">—</span>{/if}</span>
            <span class="risk" class:error={serious(h.risk)}>{#if worst(h.risk)}{t('risk_' + worst(h.risk), h.risk[worst(h.risk)])}{:else}<span class="low none-yet">—</span>{/if}</span>
            <span class="low extra">{when(h.checked)}</span><span class="low extra">{when(h.updated)}</span>
          </div>
        {/each}
      {/each}
      {#if !shown.length}<p class="none">{t(filtered ? 'none_filtered' : 'none_match')}</p>{/if}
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
          {#if host.waiting}<p>{t('waiting_' + host.waiting.kind)}{#if host.waiting.until} {t('waiting_until', when(host.waiting.until))}{/if} {#if can('operator')}<button class="link" onclick={() => act(async () => { await api('DELETE', `/hosts/${host.id}/waiting`); await refresh(); })}>{t('cancel_it')}</button>{/if}</p>{/if}
          {#if host.reboot}<p>{t('reboot_needed')} {#if updatable(host)}<button class="link" onclick={() => confirmRun('reboot', [host])}>{t('reboot')}</button>{/if}</p>{/if}
          {#if serious(host.risk)}<p class="error">{[host.risk.exploited && t('risk_exploited', host.risk.exploited), host.risk.critical && t('risk_critical', host.risk.critical)].filter(Boolean).join(', ')}</p>{/if}
          {#if needs(host).length}<p>{t('depends_on', needs(host).join(', '))}</p>{/if}
          {#if can('operator')}<div class="act">
            {#if free(host)}
              {#if host.packages?.length && updatable(host)}<button class="btn" onclick={() => (asking = [host])}>{t('update')}</button>{/if}
              <button class="btn" onclick={() => act(() => start('search', [host.id]))}>{t('search_updates')}</button>
              {#if updatable(host)}<button class="btn" onclick={() => confirmRun('reboot', [host])}>{t('reboot')}</button>{/if}
            {/if}
            <button class="btn" disabled={host.busy || testing} onclick={() => test(host)}>{t('test')}</button>
            {#if can('admin')}<a class="btn" href="#/hosts/{host.id}/edit">{t('edit')}</a>
            <button class="btn red" disabled={host.busy} onclick={() => (deleting = true)}>{t('delete')}</button>{/if}
          </div>{/if}
        </div>
        <div class="body">
          {#each host.snapshots as s (s.id)}
            <div class="snap"><span>{t('snapshot_of', when(s.created))}{#if s.error}<br><span class="error">{tr(s.error)}</span>{/if}</span>
              {#if can('operator')}<button class="btn" disabled={!updatable(host)} onclick={() => (returning = s)}>{t('go_back')}</button>
              <button class="btn" disabled={host.busy} onclick={() => (dropping = s)}>{t('delete')}</button>{/if}</div>
          {/each}
          {#if host.packages?.length}<p class="sub">{t('packages_n', host.packages.length)}</p>{#key host.id}<Changes {host} />{/key}
          {:else}<p class="sub">{host.packages ? t('nothing_pending') : t('not_searched')}</p>{/if}
          {#if host.left_out.length}<p class="sub">{t('left_out', host.left_out.join(', '))}</p>{/if}
          <Health {host} />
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
  .off{display:none}  .link{text-decoration:underline}
  .snap{display:grid;grid-template-columns:minmax(0,1fr) auto auto;gap:6px;align-items:center;padding:8px 18px;border-bottom:1px solid var(--line)}
  .head{padding-top:10px}
  .tools{display:flex;flex-wrap:wrap;justify-content:space-between;gap:0 12px;align-items:flex-start;padding-inline-start:8px}
  .tools .buttons{padding-bottom:8px}
  .filters{display:flex;flex-wrap:wrap;gap:8px;align-items:center;padding-bottom:10px}.filters select{width:auto;height:28px;max-width:220px}.filters input{width:240px;height:28px}
  .cols button{display:inline-flex;align-items:center;gap:5px}.cols button:hover,.cols [aria-sort] button{color:var(--ink)}
  :global(.touch) .filters :is(select,input){height:42px}:global(.phone) .filters input{flex:1 1 55%;width:auto}:global(.phone) .filters select{flex:1 1 40%;max-width:none}:global(.phone) .filters{padding-inline-end:12px}
  .row{grid-template-columns:28px minmax(110px,1.6fr) minmax(156px,1fr) minmax(90px,.9fr) minmax(80px,.8fr) minmax(0,.7fr) minmax(0,.7fr)}
  .row>span:first-child{text-overflow:clip;padding:0}
  .tag{margin-inline-start:8px}.name{margin-inline-start:9px;overflow:hidden;text-overflow:ellipsis}.os{display:flex;align-items:center;gap:7px}
  .row a{align-self:stretch;display:flex;align-items:center}
  .work:not(.wide) .extra{display:none}.work:not(.wide) .row{grid-template-columns:28px minmax(110px,1.5fr) minmax(150px,1fr) minmax(90px,.9fr) minmax(110px,.9fr)}
  :global(.touch) .row{grid-template-columns:44px minmax(110px,1.6fr) minmax(170px,1fr) minmax(90px,1fr) minmax(90px,.8fr)}
  :global(.touch) .row>.extra{display:none}
  :global(.touch) .row>span:first-child{display:grid;align-items:center}
  :global(.touch) .row a{font-weight:500}
  :global(.phone) .tools{display:block;padding:0 0 0 8px}
  :global(.phone) .tools .buttons{margin-inline-start:-8px}:global(.phone) .tools .buttons .btn{flex:1 1 auto}:global(.phone) .tools .buttons>span{flex:1 0 100%}
  :global(.phone) .row.cols{display:none}
  :global(.phone) .row.host{grid-template-columns:44px minmax(0,1fr) auto;padding-block:8px;gap:0 2px}
  :global(.phone) .host>span:first-child{grid-row:1/span 2;align-self:center}
  :global(.phone) .host a{grid-column:2/-1;font-size:16px;min-height:28px}
  :global(.phone) .host .risk{grid-column:2/-1}:global(.phone) .host .risk:has(.none-yet){display:none}
  :global(.phone) .host .state{grid-column:2;color:var(--mid)}
  :global(.phone) .extra,:global(.phone) .none-yet{display:none}
</style>
