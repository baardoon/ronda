<script>
  // What a finished run leaves: how it went, what is left to do and what changed.
  import { can, app, confirmRun, duration, fullDate, t, tr, who } from './app.svelte.js';
  import Groups from './Groups.svelte';
  import Icon from './Icon.svelte';
  import Packages from './Packages.svelte';
  import { print, save } from './paper.js';
  let { run, meta, hosts, title, stepOf, onopen, side = true } = $props();
  let node = $state(), by = $state('package');

  const of = (...status) => hosts.filter((h) => status.includes(h.status));
  const failed = $derived(of('failed', 'interrupted', 'reverted'));
  const groups = $derived([
    { status: 'changed', label: t(meta.kind === 'update' ? 'sum_updated' : meta.kind === 'reboot' ? 'sum_rebooted' : 's_changed'), hosts: of('changed') },
    { status: 'ok', label: t(meta.kind === 'update' ? 'sum_same' : 's_ok'), hosts: of('ok', 'skipped') },
    { status: 'failed', label: t('s_failed'), hosts: of('failed') },
    { status: 'interrupted', label: t('s_interrupted'), hosts: of('interrupted') },
    { status: 'reverted', label: t('s_reverted'), hosts: of('reverted') },
    { status: 'offline', label: t('s_offline'), hosts: of('offline') },
    { status: 'not_started', label: t('s_not_started'), hosts: of('not_started') },
  ]);
  const found = (h) => h.steps.search?.data.packages ?? [];
  const undone = (h) => !!h.steps.rollback?.data.restored;
  const done = (h) => h.steps.upgrade?.status === 'changed' && !undone(h);
  const took = (h) => run.steps.reduce((n, s) => n + (h.steps[s].seconds || 0), 0);
  const slowest = $derived(hosts.length > 1 ? hosts.toSorted((a, b) => took(b) - took(a))[0] : null);

  const reboot = $derived(hosts.filter((h) => (h.steps.reboot?.data.reboot_required ?? h.steps.restart?.data.reboot_required ?? h.steps.check_before?.data.reboot_required)));
  // Those that can be now: it may be an old run.
  const waiting = $derived((app.hosts ?? []).filter((h) => h.reboot && !h.busy && !h.is_self && reboot.some((r) => r.name === h.name)));
  const services = $derived(hosts.filter((h) => h.steps.restart?.data.not_restarted?.length));

  // What was installed; in a search, what is waiting.
  const installed = $derived(hosts.some(done));
  const list = $derived(hosts.filter((h) => found(h).length && (installed ? done(h) : h.steps.search.status === 'ok')));
  const total = $derived(list.reduce((n, h) => n + found(h).length, 0));
  const safe = $derived(list.reduce((n, h) => n + found(h).filter((p) => p.security).length, 0));
  const packages = $derived.by(() => {
    const all = {};
    for (const h of list) for (const p of found(h)) {
      const one = (all[[p.name, p.current, p.candidate]] ??= { ...p, hosts: [] });
      one.hosts.push(h.name); one.security ||= p.security;
    }
    return Object.values(all).sort((a, b) => b.security - a.security || b.hosts.length - a.hosts.length || a.name.localeCompare(b.name));
  });
  const name = $derived(`${app.project}-${run.id}`);
</script>

<section class={side ? 'det' : 'alone'} aria-label={t('summary')} bind:this={node}>
  <div class="dh">
    <h1 class="onpaper">{meta.playbook?.path ?? t('kind_' + meta.kind)}</h1>
    <p class="onpaper">{fullDate(run.started)}, {who(meta.user)}. {t('run_' + run.status)}</p>
    <h2 class="screen">{t('summary')}</h2>
    <p>{t('took', duration((run.finished || run.started) - run.started))}{#if slowest && took(slowest) >= 1}. {t('slowest', slowest.name, duration(took(slowest)))}{/if}</p>
    <div class="act screen"><button class="btn" onclick={() => print(node)}>{t('print')}</button><button class="btn" onclick={() => save(node, name)}>{t('download')}</button></div>
  </div>
  <div class="body">
    <Groups {groups} href={() => ''} />
    {#if failed.length}
      <p class="sub">{t('why_failed')}</p>
      {#each failed as h (h.name)}
        <button class="line" onclick={() => onopen(h)}><span class="state failed"><Icon status={h.status} /></span><b>{h.name}</b><span class="mid">{title(stepOf(h))}</span>{#if h.message}<span class="why">{tr(h.message)}</span>{/if}</button>
      {/each}
    {/if}
    {#if reboot.length || services.length}
      <p class="sub">{t('left_to_do')}</p>
      {#if reboot.length}<p class="plain">{t('reboot_these', reboot.map((h) => h.name).join(', '))}</p>{#if waiting.length && can('operator')}<p class="plain screen"><button class="btn" onclick={() => confirmRun('reboot', waiting)}>{t('reboot_now', waiting.length)}</button></p>{/if}{/if}
      {#each services as h (h.name)}<p class="plain">{h.name}. {t('restart_later', h.steps.restart.data.not_restarted.join(', '))}</p>{/each}
    {/if}
    {#if list.length}
      <div class="sub heading"><span>{t(installed ? 'sum_packages' : 'sum_pending', total)}{#if safe}, {t('sum_security', safe)}{/if}</span>
        {#if list.length > 1}<span class="by screen"><button aria-pressed={by === 'package'} onclick={() => (by = 'package')}>{t('by_package')}</button><button aria-pressed={by === 'host'} onclick={() => (by = 'host')}>{t('by_host')}</button></span>{/if}</div>
      {#if by === 'package'}
        {#each packages as p (p.name + p.current + p.candidate)}
          <div class="pk">{p.name}<i>{p.security ? t('security') : ''}</i><span>{p.current && p.current + ' → '}{p.candidate}</span>
            {#if hosts.length > 1}{#if p.hosts.length > 3}<details><summary>{t('in_hosts', p.hosts.length)}</summary><p>{p.hosts.join(', ')}</p></details>{:else}<p>{p.hosts.join(', ')}</p>{/if}{/if}</div>
        {/each}
      {:else}
        {#each list as h (h.name)}<details class="of"><summary><b>{h.name}</b><span class="low">{t('packages_n', found(h).length)}</span></summary><Packages packages={found(h)} /></details>{/each}
      {/if}
    {:else if hosts.some((h) => h.steps.search?.status === 'ok')}<p class="sub">{t('nothing_pending')}</p>{/if}
  </div>
</section>

<style>
  .alone{overflow:auto}
  .line{display:grid;grid-template-columns:14px minmax(0,1fr) minmax(0,1.2fr);gap:2px 9px;align-items:center;width:100%;min-height:34px;padding:5px 18px;border-bottom:1px solid var(--line)}
  .line:hover{background:var(--hover)}b{font-weight:500;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .why{grid-column:2/-1;color:var(--bad);overflow-wrap:anywhere}
  .plain{padding:6px 18px 8px;font-weight:400;overflow-wrap:anywhere}
  .heading{display:flex;justify-content:space-between;align-items:center;gap:10px}
  .by{flex:none}.by button{padding:3px 8px;border-radius:5px;color:var(--mid)}.by button[aria-pressed=true]{background:var(--sel);color:var(--ink)}
  .pk p,.pk details{grid-column:1/-1;color:var(--mid);font-weight:400;overflow-wrap:anywhere}.pk summary{padding:0;margin:0!important}
  .of{border-bottom:1px solid var(--line)}.of summary{display:flex;justify-content:space-between;gap:10px;padding:8px 18px;margin:0!important;color:inherit}
  .of summary:hover{background:var(--hover)}.onpaper{text-align:start}
  :global(.touch) .by button{min-height:40px;padding:0 12px}
</style>
