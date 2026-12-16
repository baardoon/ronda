<script>
  import { tick } from 'svelte';
  import { api, can, canReboot, confirmRun, app, duration, go, refresh, t, when, who, tr } from '../lib/app.svelte.js';
  import Dialog from '../lib/Dialog.svelte';
  import Icon from '../lib/Icon.svelte';
  import Overview from '../lib/Overview.svelte';
  import Packages from '../lib/Packages.svelte';
  import Rollback from '../lib/Rollback.svelte';
  import Summary from '../lib/Summary.svelte';
  let { id, onfind } = $props();
  let run = $state(null), hosts = $state([]), meta = $state({}), error = $state(''), lost = $state(false);
  let returning = $state(false), cutting = $state(false);
  // The columns of a playbook are its own plays and roles.
  const title = (s, prefix = 'long_') => run.titles?.[s] ?? t(prefix + s);
  let brief = $state(true);      // in a small window there is no room for the summary and the list
  let filter = $state('all'), sel = $state(null), raw = $state(false), now = $state(Date.now() / 1000);
  let text = $state(''), next = 0, loading = false, again = false, source;

  const touched = $derived(hosts.filter((h) => !['waiting', 'running'].includes(h.status)).length);
  const failed = $derived(hosts.filter((h) => ['failed', 'interrupted'].includes(h.status)));
  const live = $derived(run?.status === 'running');
  const filters = { all: () => true, tab_running: (h) => h.status === 'running', with_failure: (h) => ['failed', 'interrupted', 'reverted'].includes(h.status),
    tab_waiting: (h) => h.status === 'waiting', tab_done: (h) => ['ok', 'changed', 'skipped', 'offline'].includes(h.status) };
  const shown = $derived(hosts.filter(filters[filter]));
  const host = $derived(hosts.find((h) => h.name === sel?.host));
  const step = $derived(host?.steps[sel.step]);
  // The way back is offered next to what failed, not only in the page of the host.
  const saved = $derived(app.hosts?.find((h) => h.name === sel?.host));
  const snapshot = $derived(!live && saved?.snapshots.find((s) => s.run_id === id));
  // Offered at the top too: at the end of a run, what is open may be a host and not the summary.
  const rebooting = $derived(live ? [] : canReboot(hosts));
  const rebootable = $derived(rebooting.find((h) => h.name === sel?.host));
  const packages = $derived(host?.steps.search?.data.packages ?? []);
  const listed = $derived(['upgrade', 'search'].includes(sel?.step) && packages.length > 0 && !raw);

  function connect() {
    source?.close();
    source = new EventSource(`/api/runs/${id}/stream`);
    source.onmessage = (e) => {
      const m = JSON.parse(e.data);
      lost = false;
      if (m.full) { ({ hosts, ...meta } = m.full); run = m.full; }
      if (m.run) run = m.run;
      if (m.hosts) { hosts = m.hosts; }
      if (m.host) { const i = hosts.findIndex((h) => h.name === m.host.name); if (i >= 0) hosts[i] = m.host; follow(m.host); }
      if (m.output && sel?.host === m.output[0] && sel.step === m.output[1]) fetchOutput();
      if (m.end) { source.close(); fetchOutput(); refresh().catch(() => {}); }
    };
    source.onerror = async () => {
      lost = true;
      if (source.readyState !== EventSource.CLOSED) return;   // it is already trying again
      try { await api('GET', '/runs/' + id); setTimeout(connect, 2000); } catch (e) {
        if (e.code === 'offline') setTimeout(connect, 2000); else { error = e.text; lost = false; }
      }
    };
  }
  connect();
  // Opened once finished, the menu does not need to show it any more.
  $effect(() => { if (run && !live && can('operator') && app.runs.some((r) => r.id === id && !r.seen && r.status !== 'running')) api('POST', `/runs/${id}/seen`).then(refresh).catch(() => {}); });
  const clock = setInterval(() => (now = Date.now() / 1000), 1000);
  $effect(() => () => { source.close(); clearInterval(clock); });

  const open = (h) => { chosen = false; pick(h.name, stepOf(h)); };
  const stepOf = (h) => run.steps.find((s) => ['failed', 'running', 'interrupted'].includes(h.steps[s].status)) ?? run.steps.findLast((s) => h.steps[s].status !== 'waiting') ?? run.steps[0];
  let chosen = false;    // a step, and not only a host: then it stays there
  function follow(h) {
    if (!chosen && sel?.host === h.name && h.status === 'running') { const s = stepOf(h); if (s !== sel.step) pick(h.name, s); }
    else if (sel?.host === h.name) fetchOutput();
  }
  // What is open covers the list, so the back button of the phone must close it.
  const detail = $derived(app.path.endsWith('/detail'));
  $effect(() => { if (app.narrow && !detail) sel = null; });
  const shut = () => (app.narrow && detail ? history.back() : (sel = null));
  function pick(name, s) { if (app.narrow && !detail) go(`/runs/${id}/detail`); sel = { host: name, step: s }; raw = false; text = ''; next = 0; fetchOutput(); }

  async function fetchOutput() {
    if (!sel) return;
    if (loading) { again = true; return; }
    loading = true;
    const of = sel;
    try {
      let part;
      do {
        part = await api('GET', `/runs/${id}/output?host=${encodeURIComponent(of.host)}&step=${of.step}&offset=${next}`);
        if (of !== sel) break;
        text += part.text; next = part.next;
      } while (part.text);
    } catch { /* the next event tries again */ }
    loading = false;
    if (again || of !== sel) { again = false; fetchOutput(); }
  }

  async function act(action) { error = ''; try { await action(); } catch (e) { error = e.text; } }
  const stop = () => act(() => api('POST', `/runs/${id}/stop`));
  const retry = (names) => act(async () => { await api('POST', `/runs/${id}/retry`, { hosts: names }); connect(); await refresh(); });
  const time = (s) => (s.status === 'running' ? duration(now - s.started) : ['ok', 'changed', 'failed'].includes(s.status) ? duration(s.seconds) : '');
  const retryable = (h) => !live && !meta.playbook && ['failed', 'interrupted', 'not_started'].includes(h.status);

  async function keys(e) {
    const move = { ArrowUp: [-1, 0], ArrowDown: [1, 0], ArrowLeft: [0, -1], ArrowRight: [0, 1] }[e.key];
    if (!move || !e.target.closest?.('.cell')) return;
    e.preventDefault();
    const y = shown.findIndex((h) => h.name === sel.host) + move[0], x = run.steps.indexOf(sel.step) + move[1];
    if (!shown[y] || !run.steps[x]) return;
    chosen = true; pick(shown[y].name, run.steps[x]);
    await tick();
    document.querySelector('.cell[aria-pressed=true]')?.focus();
  }
</script>

<svelte:window onkeydown={(e) => { if (e.key === 'Escape' && sel && !document.querySelector('dialog')) shut(); else keys(e); }} />

<div class="bar">
  <p><a href="#/runs">{t('runs')}</a> / <span>{id}</span></p>
  <button class="btn find" onclick={onfind}>{t('find')}<kbd>Ctrl K</kbd></button>
  {#if live && can('operator') && !run.partial}<button class="btn" disabled={!!run.reason} onclick={stop}>{t('stop')}</button>{#if meta.playbook && run.reason}<button class="btn red" onclick={() => (cutting = true)}>{t('cut_now')}</button>{/if}
  {:else if failed.length && !live && !meta.playbook && can('operator')}<button class="btn" onclick={() => retry([])}>{t('retry_failed')}</button>{/if}
  {#if rebooting.length}<button class="btn" onclick={() => confirmRun('reboot', rebooting)}>{rebooting.length === 1 ? t('reboot') : t('reboot_now', rebooting.length)}</button>{/if}
</div>
{#if !run}<p class="none" class:error>{error || t('loading')}</p>{:else}
  <div class="head">
    <h1>{meta.playbook?.path ?? t('kind_' + meta.kind)}</h1>
    <div class="facts">
      <strong role="status">{live ? (run.reason ? t(run.reason === 'failures' ? 'stopping_failures' : run.reason === 'window' ? 'stopping_window' : meta.playbook ? 'stopping_task' : 'stopping') : t('in_progress', touched, hosts.length)) : t('run_' + run.status)}</strong>
      <span>{duration((live ? now : run.finished || run.started) - run.started)}</span><span>{when(run.started)}, {who(meta.user)}</span>
      {#if meta.playbook}<span>{meta.playbook.name}, {meta.playbook.commit.slice(0, 7)}</span>{#if meta.playbook.check}<span>{t('simulation')}</span>{/if}{/if}
      {#if lost}<span class="error">{t('offline')}</span>{/if}
      {#if run.partial}<span>{t('partial_run')}</span>{/if}
      {#if error}<span class="error" role="alert">{error}</span>{/if}
    </div>
    <div class="progress" role="progressbar" aria-label={t('overview')} aria-valuemin="0" aria-valuemax={hosts.length} aria-valuenow={touched}>
      <span class="p-ok" style:flex-grow={touched - failed.length}></span><span class="p-bad" style:flex-grow={failed.length}></span><span class="p-run" style:flex-grow={hosts.filter((h) => h.status === 'running').length}></span><span style:flex-grow={hosts.filter((h) => h.status === 'waiting').length}></span>
    </div>
    <div class="tabs">
      {#if app.narrow && !live}<button aria-pressed={brief} onclick={() => (brief = true)}>{t('summary')}</button>{/if}
      {#each Object.keys(filters) as key}
        <button aria-pressed={filter === key && !(app.narrow && !live && brief)} onclick={() => { filter = key; brief = false; }}>{t(key)}<span>{hosts.filter(filters[key]).length}</span></button>
      {/each}
    </div>
  </div>
  <div class="work" class:wide={!host && app.narrow} class:ended={!live && !host && !app.narrow}>
    {#if app.narrow && !live && brief}<Summary {run} {meta} {hosts} {title} {stepOf} onopen={open} side={false} />{:else}
    <div class="grid">
      <div class="row cols matrix" style:--n={run.steps.length || 1} style:--w={meta.playbook ? '84px' : '0px'}><span>{t('hosts')}</span>{#each run.steps as s}<span title={title(s)}>{title(s, 'step_')}</span>{/each}</div>
      {#each [false, true] as critical}
        {@const group = shown.filter((h) => h.critical === critical)}
        {#if group.length && critical}<div class="group">{t('critical')}<span>{t('critical_hint')}</span></div>{/if}
        {#each group as h (h.name)}
          <div class="row matrix host" style:--n={run.steps.length || 1} style:--w={meta.playbook ? '84px' : '0px'}>
            {#if app.phone}<button class="who" onclick={() => open(h)}><b>{h.name}</b><span class="mid">{['failed', 'running', 'interrupted'].includes(h.status) ? title(stepOf(h)) + ', ' : ''}{t('s_' + h.status)}</span></button>
            {:else}<button class="called" onclick={() => open(h)}>{h.name}</button>{/if}
            {#each run.steps as s}
              {@const c = h.steps[s]}
              <button class="cell {c.status}" aria-pressed={sel?.host === h.name && sel.step === s} aria-label="{h.name}, {title(s)}: {t('s_' + c.status)}"
                onclick={() => { chosen = true; pick(h.name, s); }}><Icon status={c.status} /><span>{time(c)}</span></button>
            {/each}
          </div>
        {/each}
      {/each}
      {#if !shown.length}<p class="none">{t('none_match')}</p>{/if}
    </div>
    {/if}
    {#if host && step}
      <section class="det" aria-label={title(sel.step)}>
        <div class="dh">
          <h2><span class="state {step.status}"><Icon status={step.status} /></span>{title(sel.step)}<button class="close" onclick={shut}>{t(app.narrow ? 'close' : live ? 'overview' : 'summary')}</button></h2>
          {#if app.phone}<div class="strip">{#each run.steps as s}<button {@attach (node) => { if (sel?.step === s) node.scrollIntoView({ block: 'nearest', inline: 'center' }); }} class="state {host.steps[s].status}" aria-pressed={sel.step === s} onclick={() => { chosen = true; pick(host.name, s); }}><Icon status={host.steps[s].status} />{title(s, 'step_')}</button>{/each}</div>{/if}
          <p>{host.name}. {t('s_' + step.status)}{time(step) && ', ' + time(step)}</p>
          {#if step.message && step.status !== 'skipped'}<p class:error={step.status === 'failed'}>{tr(step.message)}</p>
          {:else if host.message && step.status === 'waiting'}<p>{tr(host.message)}</p>{/if}
          {#if sel.step === 'restart' && step.data.restarted}
            <p>{step.data.restarted.length ? t('restarted', step.data.restarted.join(', ')) : step.data.rebooted ? '' : t('nothing_restarted')}</p>
            {#if step.data.rebooted}<p>{t('rebooted')}</p>{/if}
            {#if step.data.not_restarted.length}<p>{t('restart_later', step.data.not_restarted.join(', '))}</p>{/if}
          {/if}
          {#if (rebootable?.reboot) || (sel.step === 'restart' && step.data.reboot_required)}<p>{t('reboot_needed')}</p>{/if}
          <div class="act" hidden={!retryable(host) && !snapshot && !rebootable && !(packages.length && ['upgrade', 'search'].includes(sel.step))}>
            {#if can('operator') && retryable(host)}<button class="btn" onclick={() => retry([host.name])}>{t('retry')}</button>{/if}
            {#if rebootable}<button class="btn" onclick={() => confirmRun('reboot', [rebootable])}>{t('reboot')}</button>{/if}
            {#if snapshot && can('operator')}<button class="btn red" disabled={saved.busy || saved.is_self} onclick={() => (returning = true)}>{t('go_back')}</button>{/if}
            {#if packages.length && ['upgrade', 'search'].includes(sel.step)}<button class="btn" onclick={() => (raw = !raw)}>{raw ? t('show_packages') : t('show_output')}</button>{/if}
          </div>
        </div>
        <!-- svelte-ignore a11y_no_noninteractive_tabindex -->
        <div class="body" tabindex="0" role="region" aria-label={t('output')}>
          {#if listed}<p class="sub">{t('packages_n', packages.length)}</p><Packages {packages} />
          {:else if text}<p class="sub">{t('output')}</p><pre>{text}</pre>
          {:else if step.status === 'waiting'}<p class="sub">{!live || host.status === 'failed' ? t('not_reached') : host.status === 'running' ? t('waits_step') : host.critical ? t('waits_critical') : t('waits_slot')}</p>
          {:else if step.status === 'skipped'}<p class="sub">{meta.playbook && sel.step !== 'snapshot' ? t('nothing_here') : sel.step === 'rollback' ? t('not_needed') : sel.step === 'backup' && packages.length ? t('no_backup') : host.steps.search?.status === 'ok' && !packages.length ? t('nothing_pending') : t('no_snapshot_here')}</p>{/if}
        </div>
      </section>
    {:else if !app.narrow && !live}<Summary {run} {meta} {hosts} {title} {stepOf} onopen={open} />
    {:else if !app.narrow}<Overview {run} {hosts} {now} {title} {stepOf} onopen={open} />{/if}
  </div>
{/if}
{#if returning && snapshot}<Rollback host={saved} {snapshot} onclose={() => (returning = false)} />{/if}
{#if cutting}<Dialog title={t('cut_title')} text={t('cut_text')} action={t('cut_now')} danger onconfirm={() => api('POST', `/runs/${id}/stop?cut=true`)} onclose={() => (cutting = false)} />{/if}

<style>
  .matrix{grid-template-columns:minmax(110px,1.5fr) repeat(var(--n),minmax(var(--w),1fr));align-items:stretch}
  .matrix{min-width:100%;width:max-content}
  .matrix>span{align-self:center}
  .ended{grid-template-columns:minmax(0,1fr) minmax(340px,460px)}
  .cols>span:not(:first-child){padding-inline-start:8px}
  .det .close{display:block}.called:hover{text-decoration:underline}
  .progress{display:flex;height:4px;margin:0 0 14px;border-radius:2px;overflow:hidden;background:var(--sel)}.progress span{flex-basis:0;transition:flex-grow .4s}.p-ok{background:var(--ok)}.p-bad{background:var(--bad)}.p-run{background:var(--run)}
  .cell{display:flex;align-items:center;gap:7px;padding:0 8px;color:var(--mid);border-radius:5px;margin:2px 0}
  .cell:hover{background:var(--sel)}
  .cell[aria-pressed=true]{background:var(--sel);box-shadow:inset 0 0 0 1px var(--low)}
  .cell.running,.cell.failed{color:var(--ink)}
  :global(.narrow) .cell span{display:none}:global(.narrow) .cell{justify-content:center}
  :global(.narrow) .cols>span:not(:first-child){text-align:center;padding:0 2px;font-size:12px}
  :global(.phone) .matrix.cols{display:none}
  :global(.phone) .matrix.host{display:flex;flex-wrap:wrap;width:auto;padding:8px 12px 4px 18px}
  .who{display:flex;flex:1 0 100%;justify-content:space-between;align-items:baseline;gap:12px;min-height:30px}.who b{font-weight:500;font-size:16px;overflow:hidden;text-overflow:ellipsis}.who span{white-space:nowrap}
  :global(.phone) .cell{flex:1 0 38px;height:42px;margin:0;background:none}
  .strip{display:flex;gap:4px;overflow-x:auto;margin:10px -18px 2px;padding:0 18px;scrollbar-width:none}
  .strip button{flex:none;height:40px;padding:0 12px;border-radius:8px;color:var(--mid)}.strip button[aria-pressed=true]{background:var(--sel);color:var(--ink)}
</style>
