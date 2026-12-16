<script>
  import { can, api, app, fullDate, go, refresh, t, tr, when } from '../lib/app.svelte.js';
  import Dialog from '../lib/Dialog.svelte';
  import Rollback from '../lib/Rollback.svelte';
  const OLD = 14 * 86400, now = Date.now() / 1000;
  let rows = $state(null), there = $state(null), error = $state(''), filter = $state('all'), of = $state(''), marked = $state([]);
  let making = $state(null), returning = $state(null), dropping = $state(null), noting = $state(null), note = $state('');

  async function load() {
    try { rows = await api('GET', '/snapshots'); } catch (e) { error = e.text; }
  }
  // Asking the platform can be slow: what is known is shown meanwhile.
  const look = () => can('operator') && api('GET', '/snapshots/others').then((found) => (there = found), () => {});
  load(); look();
  $effect(() => { void app.runs.map((r) => r.status).join(); load(); });

  const old = (s) => now - s.created > OLD;
  const gone = (s) => there?.gone.includes(s.id);
  const filters = { all: () => true, snap_kept: (s) => s.keep, snap_old: old, with_failure: (s) => s.error || gone(s) };
  const names = $derived([...new Set((rows ?? []).map((s) => s.host).filter(Boolean))].sort());
  const within = $derived((rows ?? []).filter((s) => !of || s.host === of));
  const shown = $derived(within.filter(filters[filter]));
  const chosen = $derived(shown.filter((s) => marked.includes(s.id) && !s.busy));
  const able = $derived((app.hosts ?? []).filter((h) => h.integration_id && !h.busy));
  const origin = (s) => (s.kind ? t('snap_from_' + (s.kind === 'playbook' ? 'playbook' : 'update')) : s.run_id ? t('snap_from_update') : t('snap_by_hand'));
  const ends = (s) => s.keep ? t('snap_stays') : s.expires == null ? t('snap_no_end') : s.expires < now ? t('snap_next') : t('snap_until', new Date(s.expires * 1000).toLocaleDateString(app.language, { day: 'numeric', month: 'short' }));
  const days = (s) => { const n = Math.max(0, Math.floor((now - s.created) / 86400)); return n ? t(n === 1 ? 'day_ago' : 'days_ago', n) : t('today'); };
  async function act(action) { error = ''; try { await action(); } catch (e) { error = e.text; } await load(); }
  const keep = (s) => act(() => api('PUT', '/snapshots/' + s.id, { keep: !s.keep, note: s.note }));
  // One after another: each one is work for the platform.
  async function drop() {
    const failed = [];
    for (const s of dropping) { try { await api('DELETE', '/snapshots/' + s.id); } catch (e) { failed.push(`${s.host ?? s.ref}: ${e.text}`); } }
    marked = []; await load(); refresh().catch(() => {});
    if (failed.length) throw { text: failed.join(' ') };
  }
  async function make() {
    await api('POST', '/snapshots', { host_id: +making.host, note: making.note, keep: making.keep });
    await load(); refresh().catch(() => {});
  }
</script>

<div class="bar"><p><span>{t('snapshots')}</span></p>{#if can('operator')}<button class="btn" disabled={!able.length} onclick={() => (making = { host: able.find((h) => h.name === of)?.id ?? able[0].id, note: '', keep: false })}>{t('take_snapshot')}</button>{/if}</div>
{#if error}<p class="none error" role="alert">{error}</p>{/if}
{#if rows && !rows.length && !there?.others.length}
  <p class="none">{t('no_snapshots_yet')}{#if !able.length && can('admin')} <a class="link" href="#/integrations">{t('integrations')}</a>{/if}</p>
{:else if rows}
  <div class="head">
    <div class="tools">
      <div class="tabs">{#each Object.keys(filters) as key}<button aria-pressed={filter === key} onclick={() => (filter = key)}>{t(key)}<span>{within.filter(filters[key]).length}</span></button>{/each}</div>
      <div class="buttons">
        {#if chosen.length}<span class="mid">{t('selected_n', chosen.length)}</span><button class="btn red" onclick={() => (dropping = chosen)}>{t('delete')}</button>{/if}
        {#if names.length > 1}<select bind:value={of} aria-label={t('hosts')}><option value="">{t('all_hosts')}</option>{#each names as n}<option>{n}</option>{/each}</select>{/if}
      </div>
    </div>
    {#if within.some(old)}<p class="hint warn">{t('snap_old_hint')}</p>{/if}
  </div>
  <div class="grid">
    <div class="row cols"><span><input type="checkbox" class:off={!can('operator')} aria-label={t('select_all')} checked={shown.length > 0 && shown.every((s) => marked.includes(s.id))} onchange={(e) => (marked = e.target.checked ? shown.map((s) => s.id) : [])}></span>
      <span>{t('host')}</span><span>{t('taken')}</span><span>{t('snap_why')}</span><span>{t('snap_end')}</span><span></span></div>
    {#each shown as s (s.id)}
      <div class="row snap" class:sel={marked.includes(s.id)}>
        <span class="tick"><input type="checkbox" class:off={!can('operator')} aria-label={t('select', `${s.host ?? s.ref}, ${fullDate(s.created)}`)} value={s.id} bind:group={marked}></span>
        <span class="who">{#if s.host}<a href="#/hosts/{s.host_id}">{s.host}</a>{:else}<span class="mid">{s.ref}, {t('host_deleted')}</span>{/if}</span>
        <span title={s.name}>{when(s.created)}<span class="low">, {days(s)}</span></span>
        <span>{#if s.kind}<a href="#/runs/{s.run_id}">{origin(s)}</a>{:else}{origin(s)}{/if}<button class="low note" disabled={!can('operator')} onclick={() => { note = s.note; noting = s; }}>{s.note || t('add_note')}</button></span>
        <span class="mid">{ends(s)}</span>
        <span class="buttons">
          {#if can('operator')}<button class="btn" disabled={!s.usable || s.busy || gone(s)} title={s.usable ? '' : t('snap_unusable')} onclick={() => (returning = s)}>{t('go_back')}</button>
          <button class="btn" onclick={() => keep(s)}>{t(s.keep ? 'release' : 'keep')}</button>
          <button class="btn red" disabled={s.busy} onclick={() => (dropping = [s])}>{t('delete')}</button>{/if}
        </span>
        {#if gone(s) || s.error}<span class="error why">{gone(s) ? t('snap_gone') : tr(s.error)}</span>{/if}
      </div>
    {/each}
    {#if !shown.length}<p class="none">{t('none_match_snap')}</p>{/if}
    {#if there?.others.length && filter === 'all'}
      <div class="group">{t('snap_others')}<span>{t('snap_others_hint')}</span></div>
      {#each there.others.filter((s) => !of || s.host === of) as s}
        <div class="row snap other"><span></span><span class="who">{s.host}</span><span>{s.created ? when(s.created) : ''}</span><span class="mid">{s.name}{#if s.detail}<span class="low">, {s.detail}</span>{/if}</span></div>
      {/each}
    {/if}
    {#each Object.entries(there?.errors ?? {}) as [name, why]}<p class="none error">{name}: {tr(why)}</p>{/each}
  </div>
{/if}

{#if making}
  <Dialog title={t('take_snapshot')} text={t('take_text')} action={t('take')} onconfirm={make} onclose={() => (making = null)}>
    <label><span>{t('host')}</span><select bind:value={making.host}>{#each able as h}<option value={h.id}>{h.name}</option>{/each}</select></label>
    <label><span>{t('note')}</span><input bind:value={making.note} maxlength="200" autocomplete="off" placeholder={t('note_example')}></label>
    <label class="check"><input type="checkbox" bind:checked={making.keep}>{t('keep_it')}</label>
  </Dialog>
{/if}
{#if noting}
  <Dialog title={t('note')} text={`${noting.host ?? noting.ref}, ${fullDate(noting.created)}`} action={t('save')}
    onconfirm={async () => { await api('PUT', '/snapshots/' + noting.id, { keep: noting.keep, note }); await load(); }} onclose={() => (noting = null)}>
    <label><span>{t('note')}</span><input bind:value={note} maxlength="200" autocomplete="off" placeholder={t('note_example')}></label>
  </Dialog>
{/if}
{#if returning}<Rollback host={{ name: returning.host }} snapshot={returning} onclose={() => (returning = null)} />{/if}
{#if dropping}
  <Dialog title={dropping.length === 1 ? t('confirm_drop') : t('confirm_drop_n', dropping.length)} text={t(dropping.length === 1 ? 'drop_text' : 'drop_text_n', [...new Set(dropping.map((s) => s.host ?? s.ref))].join(', '))} action={t('delete')} danger onconfirm={drop} onclose={() => (dropping = null)} />
{/if}

<style>
  .off{display:none}  .head{padding-top:10px}.tools{display:flex;flex-wrap:wrap;justify-content:space-between;gap:0 12px;padding-inline-start:8px}.tools .buttons{padding-bottom:8px}.tools select{width:auto;height:28px}
  .warn{padding-bottom:10px}.link,.who a{text-decoration:none}.link{text-decoration:underline}.row a:hover{text-decoration:underline}
  .row{grid-template-columns:28px minmax(90px,1fr) minmax(130px,1.1fr) minmax(130px,1.5fr) minmax(110px,1fr) 290px;padding-block:4px}
  .row>span:first-child{text-overflow:clip;padding:0}.who{font-weight:500}
  .note{margin-inline-start:8px}.note:hover{text-decoration:underline}
  .why{grid-column:2/-1;white-space:normal;padding-bottom:4px}.row .btn{padding:0 10px}.row .buttons{flex-wrap:nowrap;justify-content:flex-end;padding-inline-end:18px}
  .other>span:last-child{grid-column:4/-1}
  :global(.touch) .tools select{height:42px}
  :global(.narrow) .row{grid-template-columns:44px minmax(0,1fr) auto;gap:2px 8px;padding-block:9px}:global(.narrow) .row.cols{display:none}
  :global(.narrow) .snap>span{grid-column:2/-1;white-space:normal;padding-inline-end:18px}:global(.narrow) .snap>.tick{grid-column:1;grid-row:1/span 4;align-self:start;padding-top:2px}
  :global(.narrow) .snap .buttons{padding-top:6px}:global(.narrow) .snap .buttons .btn{flex:1 1 auto}
</style>
