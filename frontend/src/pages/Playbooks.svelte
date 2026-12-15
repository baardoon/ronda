<script>
  import { api, app, go, refresh, t, when } from '../lib/app.svelte.js';
  import Dialog from '../lib/Dialog.svelte';
  const empty = { name: '', url: '', branch: '', login: '', secret: '' };
  let saved = $state(null), form = $state(null), error = $state(''), busy = $state(false), deleting = $state(null);
  let review = $state(null), running = $state(null);
  const hosts = $derived((app.hosts ?? []).filter((h) => !h.is_self));
  const short = (commit) => commit.slice(0, 7);
  async function act(action) {
    error = ''; busy = true;
    try { await action(); } catch (e) { error = e.text ?? String(e); }
    busy = false;
  }
  const load = async () => { saved = await api('GET', '/repositories'); };
  act(load);
  const open = async (r) => { review = null; const read = await api('GET', `/repositories/${r.id}/changes`); review = { ...read, id: r.id, first: !r.approved }; };
  const add = (e) => { e.preventDefault(); act(async () => {
    const { id } = await api('POST', '/repositories', $state.snapshot(form));
    form = null; await load(); await open(saved.find((r) => r.id === id));
  }); };
  const check = (r) => act(async () => {
    try { await api('POST', `/repositories/${r.id}/fetch`); } finally { await load(); }
    const now = saved.find((x) => x.id === r.id);
    if (now.latest !== now.approved) await open(now);
  });
  const approve = () => act(async () => {
    try { await api('POST', `/repositories/${review.id}/approve`, { commit: review.commit }); review = null; } finally { await load(); }
  });
  const run = (e) => { e.preventDefault(); act(async () => {
    const { id } = await api('POST', `/repositories/${running.id}/run`, { playbook: running.path, hosts: $state.snapshot(running.hosts), check: running.check });
    refresh().catch(() => {}); go('/runs/' + id);
  }); };
  const colour = (line) => (/^\+(?!\+\+)/.test(line) ? 'added' : /^-(?!--)/.test(line) ? 'removed' : /^diff /.test(line) ? 'file' : '');
</script>

<div class="bar"><p><span>{t('playbooks')}</span></p><button class="btn" onclick={() => (form = form ? null : { ...empty })}>{form ? t('cancel') : t('add_repository')}</button></div>
<div class="grid">
  {#if form}
    <form class="form pad" onsubmit={add}>
      <p>{t('trust_repository')}</p>
      <label><span>{t('name')}</span><input bind:value={form.name} required maxlength="64" autocomplete="off"></label>
      <label><span>{t('repository_url')}</span><input bind:value={form.url} required type="url" maxlength="500" autocomplete="off" spellcheck="false" placeholder="https://git.example.com/team/playbooks.git"></label>
      <label><span>{t('branch')}</span><input bind:value={form.branch} maxlength="200" autocomplete="off" spellcheck="false"><span class="hint">{t('branch_hint')}</span></label>
      <label><span>{t('git_login')}</span><input bind:value={form.login} maxlength="100" autocomplete="off" spellcheck="false"></label>
      <label><span>{t('git_token')}</span><input bind:value={form.secret} type="password" autocomplete="new-password"><span class="hint">{t('git_token_hint')}</span></label>
      <div class="buttons"><button class="btn main" disabled={busy}>{busy ? t('loading') : t('save')}</button></div>
    </form>
  {/if}
  {#if error}<p class="none error" role="alert">{error}</p>{/if}
  {#if saved && !saved.length && !form}<p class="none">{t('no_repositories')}</p>{/if}
  {#each saved ?? [] as r (r.id)}
    <div class="group repo">
      <div><b>{r.name}</b><span title={r.url}>{r.url}{r.branch && `, ${r.branch}`}</span></div>
      {#if r.latest !== r.approved && review?.id !== r.id}<button class="btn main" disabled={busy} onclick={() => act(() => open(r))}>{t('review_changes')}</button>{/if}
      <button class="btn" disabled={busy} onclick={() => check(r)}>{t('look_for_changes')}</button>
      <button class="btn red" onclick={() => (deleting = r)}>{t('delete')}</button>
      <p class="low">{r.approved ? t('approved_version', short(r.approved)) : t('nothing_approved')}{r.approved && r.latest !== r.approved ? ' ' + t('newer_version', short(r.latest)) : ''} {t('looked', when(r.checked))}</p>
    </div>
    {#if review?.id === r.id}
      <section class="pad review">
        <p>{t(review.first ? 'review_first' : 'review_next', short(review.commit))}</p>
        {#if review.commits.length}<ul>{#each review.commits as line}<li>{line}</li>{/each}</ul>{/if}
        {#if review.truncated}<p class="error">{t('diff_cut')}</p>{/if}
        <!-- svelte-ignore a11y_no_noninteractive_tabindex -->
        <pre tabindex="0" aria-label={t('review_changes')}>{#each review.diff.split('\n') as line}<span class={colour(line)}>{line + '\n'}</span>{/each}</pre>
        <p>{t('approve_warning')}</p>
        <div class="buttons"><button class="btn main" disabled={busy} onclick={approve}>{t('approve')}</button><button class="btn" onclick={() => (review = null)}>{t('close')}</button></div>
      </section>
    {/if}
    {#if r.approved && !r.playbooks.length}<p class="none">{t('no_playbooks')}</p>{/if}
    {#each r.playbooks as path}
      <div class="row"><span>{path}</span><button class="btn" onclick={() => (running = running?.id === r.id && running.path === path ? null : { id: r.id, path, hosts: [], check: true })}>{t('run_it')}</button></div>
      {#if running?.id === r.id && running.path === path}
        <form class="form pad" onsubmit={run}>
          <fieldset><legend>{t('which_hosts')}</legend>{#each hosts as h (h.id)}<label class="check" title={h.tags.join(', ')}><input type="checkbox" value={h.id} bind:group={running.hosts} disabled={h.busy}>{h.name}</label>{/each}</fieldset>
          <p class="hint">{t('groups_hint')}</p>
          <label class="check"><input type="checkbox" bind:checked={running.check}>{t('simulate')}</label>
          <p class="hint">{t('simulate_hint')}</p>
          {#if !running.check}<p>{t('no_snapshot_playbook')}</p>{/if}
          <div class="buttons"><button class="btn main" disabled={busy || !running.hosts.length}>{t(running.check ? 'simulate_now' : 'run_it')}</button></div>
        </form>
      {/if}
    {/each}
  {/each}
</div>
{#if deleting}
  <Dialog title={t('confirm_delete', deleting.name)} text={t('delete_repository_text')} action={t('delete')} danger
    onconfirm={async () => { await api('DELETE', '/repositories/' + deleting.id); review = running = null; await load(); }} onclose={() => (deleting = null)} />
{/if}

<style>
  .row{grid-template-columns:minmax(0,1fr) auto;padding-inline-end:18px}
  .repo{display:flex;flex-wrap:wrap;align-items:center;gap:6px 8px}.repo div{flex:1 1 200px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.repo b{font-weight:500}.repo p{flex-basis:100%;font-weight:400}
  .pad{padding:16px 18px;border-bottom:1px solid var(--line);max-width:none}.form.pad>*{max-width:560px}
  .review{display:grid;gap:12px}.review pre{max-height:50vh;overflow:auto;border:1px solid var(--line);border-radius:6px;padding:10px 12px}
  .review ul{margin:0;padding-inline-start:18px;max-height:120px;overflow:auto}
  .added{color:var(--ok)}.removed{color:var(--bad)}.file{color:var(--ink);font-weight:600}
  fieldset{border:0;margin:0;padding:0;display:flex;flex-wrap:wrap;gap:6px 14px}legend{padding:0 0 6px;color:var(--mid)}
</style>
