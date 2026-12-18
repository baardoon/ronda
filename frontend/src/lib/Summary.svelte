<script>
  // What a finished run leaves: how it went, what is left to do and what changed.
  import { app, canReboot, confirmRun, duration, fullDate, stale, t, toReboot, tr, who } from './app.svelte.js';
  import Groups from './Groups.svelte';
  import Icon from './Icon.svelte';
  import Packages from './Packages.svelte';
  import { print, save } from './paper.js';
  let { run, meta, hosts, title, stepOf, onopen, side = true } = $props();
  let node = $state(), by = $state('host'), open = $state(null);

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

  const reboot = $derived(toReboot(hosts));
  const waiting = $derived(canReboot(hosts));
  const services = $derived(hosts.filter((h) => stale(h).length));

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

  // Each host in one line: what was done to it, without opening its steps.
  const updating = $derived(!meta.playbook && hosts.some((h) => h.steps.search));
  function facts(h) {
    const s = h.steps, out = [], mine = found(h), safe = mine.filter((p) => p.security).length;
    const count = (key) => t(key, mine.length) + (safe ? ` (${t('sum_security', safe)})` : '');
    if (undone(h)) out.push(t('fact_reverted'));
    else if (done(h)) out.push(count('fact_updated'));
    else if (s.search?.status === 'ok' && mine.length) out.push(count(meta.kind === 'update' ? 'fact_not_updated' : 'fact_pending'));
    else if (s.search?.status === 'ok') out.push(t('fact_nothing'));
    if (s.snapshot?.status === 'changed') out.push(t('fact_snapshot'));
    const r = s.restart?.data ?? {};
    if (r.rebooted) out.push(t('fact_rebooted'));
    else if (r.restarted?.length) out.push(t('restarted', r.restarted.join(', ')));
    if (r.reboot_required || s.check_before?.data.reboot_required && !s.restart) out.push(t('fact_needs_reboot'));
    if (r.not_restarted?.length) out.push(t('fact_left', r.not_restarted.join(', ')));
    return out;
  }
  // In a playbook, what each host changed: its tasks, column by column.
  const changes = (h) => run.steps.flatMap((s) => (h.steps[s].data.changes ?? []).map((c) => ({ ...c, where: title(s) })));
  const changedHosts = $derived(meta.playbook ? hosts.filter((h) => changes(h).length) : []);
  const unchanged = $derived(meta.playbook ? hosts.filter((h) => !changes(h).length && ['ok', 'changed', 'skipped'].includes(h.status)) : []);
  const colour = (line) => (/^\+(?!\+\+)/.test(line) ? 'added' : /^-(?!--)/.test(line) ? 'removed' : '');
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
      {#if reboot.length}<p class="plain">{t('reboot_these', reboot.map((h) => h.name).join(', '))}</p>{/if}
      {#each services as h (h.name)}<p class="plain">{h.name}. {t('restart_later', h.steps.restart.data.not_restarted.join(', '))}</p>{/each}
      {#if waiting.length}<p class="plain screen"><button class="btn" onclick={() => confirmRun('reboot', waiting)}>{t('reboot_now', waiting.length)}</button></p>{/if}
    {/if}
    {#if updating}
      <div class="sub heading"><span>{#if list.length}{t(installed ? 'sum_packages' : 'sum_pending', total)}{#if safe}, {t('sum_security', safe)}{/if}{:else}{t('by_host')}{/if}</span>{#if list.length}<span class="by screen"><button aria-pressed={by === 'host'} onclick={() => (by = 'host')}>{t('by_host')}</button><button aria-pressed={by === 'package'} onclick={() => (by = 'package')}>{t('by_package')}</button></span>{/if}</div>
      {#if by === 'host'}
        {#each hosts as h (h.name)}
          {@const mine = found(h)}
          <div class="each">
            <button class="top" disabled={!mine.length} aria-expanded={mine.length ? open === h.name : undefined} onclick={() => (open = open === h.name ? null : h.name)}>
              <span class="state {h.status}"><Icon status={h.status} /></span><b>{h.name}</b><span class="low">{took(h) >= 1 ? duration(took(h)) : ''}</span>
            </button>
            <p>{facts(h).join(' · ') || t('s_' + h.status)}</p>
            {#if h.message && ['failed', 'interrupted', 'reverted'].includes(h.status)}<p class="why">{tr(h.message)}</p>{/if}
            {#if mine.length}<div class="mine" class:shut={open !== h.name}><Packages packages={mine} /></div>{/if}
          </div>
        {/each}
      {/if}
    {/if}
    {#if meta.playbook && (changedHosts.length || unchanged.length)}
      <p class="sub">{t(meta.playbook.check ? 'would_change' : 'what_changed')}</p>
      {#each changedHosts as h (h.name)}
        <details class="of" open={changedHosts.length === 1}><summary><b>{h.name}</b><span class="low">{t('changes_n', changes(h).length)}</span></summary>
          {#each changes(h) as c}
            <div class="change"><p>{#if c.where !== c.task}<span class="low">{c.where}</span> {/if}{c.task}</p>{#if c.diff}<pre>{#each c.diff.split('\n') as line}<span class={colour(line)}>{line + '\n'}</span>{/each}</pre>{/if}</div>
          {/each}
        </details>
      {/each}
      {#if unchanged.length}<p class="plain mid">{t('no_changes_in', unchanged.map((h) => h.name).join(', '))}</p>{/if}
    {/if}
    {#if list.length && !updating}
      <div class="sub heading"><span>{t(installed ? 'sum_packages' : 'sum_pending', total)}{#if safe}, {t('sum_security', safe)}{/if}</span></div>
    {/if}
    {#if list.length && (!updating || by === 'package')}
      {#each packages as p (p.name + p.current + p.candidate)}
        <div class="pk">{p.name}<i>{p.security ? t('security') : ''}</i><span>{p.current && p.current + ' → '}{p.candidate}</span>
          {#if hosts.length > 1}{#if p.hosts.length > 3}<details><summary>{t('in_hosts', p.hosts.length)}</summary><p>{p.hosts.join(', ')}</p></details>{:else}<p>{p.hosts.join(', ')}</p>{/if}{/if}</div>
      {/each}
    {:else if !list.length && !updating && hosts.some((h) => h.steps.search?.status === 'ok')}<p class="sub">{t('nothing_pending')}</p>{/if}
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
  .each{padding:6px 18px 8px;border-bottom:1px solid var(--line);display:grid;gap:2px}.each p{font-weight:400;color:var(--mid);overflow-wrap:anywhere}.each .why{color:var(--bad)}
  .shut{display:none}:global(.paper) .shut{display:block}
  .each :global(.pk){margin:4px -18px -8px;padding-inline:18px}
  .top{display:grid;grid-template-columns:14px minmax(0,1fr) auto;gap:9px;align-items:center;width:100%;min-height:26px}.top:disabled{cursor:default;color:inherit}.top:not(:disabled):hover b{text-decoration:underline}
  .change{padding:6px 18px 8px;border-top:1px solid var(--line)}.change p{font-weight:400;overflow-wrap:anywhere}
  .change pre{margin:4px 0 0;padding:0;font-size:12px;max-height:360px;overflow:auto}.added{color:var(--ok)}.removed{color:var(--bad)}
  .pk p,.pk details{grid-column:1/-1;color:var(--mid);font-weight:400;overflow-wrap:anywhere}.pk summary{padding:0;margin:0!important}
  .of{border-bottom:1px solid var(--line)}.of summary{display:flex;justify-content:space-between;gap:10px;padding:8px 18px;margin:0!important;color:inherit}
  .of summary:hover{background:var(--hover)}.onpaper{text-align:start}
  :global(.touch) .by button{min-height:40px;padding:0 12px}
</style>
