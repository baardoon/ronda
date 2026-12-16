<script>
  import { can, api, app, go, refresh, t, when } from '../lib/app.svelte.js';
  import Dialog from '../lib/Dialog.svelte';
  import Recipe from '../lib/Recipe.svelte';
  const empty = { id: 0, name: '', url: '', branch: '', login: '', secret: '', vault: '', key_id: null, host_key: '', fingerprint: '' };
  let keys = $state([]);
  const ssh = $derived(form && /^(ssh:\/\/|[^/\s:]+@[^/\s:]+:)/.test(form.url.trim()));
  let saved = $state(null), form = $state(null), error = $state(''), busy = $state(false), deleting = $state(null);
  let review = $state(null), upload = $state(null), making = $state(null), running = $state(null);
  const hosts = $derived((app.hosts ?? []).filter((h) => !h.is_self));
  const able = (h) => !h.busy && !(running.made && h.system !== 'linux');
  const everyone = $derived(running ? hosts.filter(able).map((h) => h.id) : []);
  const short = (commit) => commit.slice(0, 7);
  async function act(action) {
    error = ''; busy = true;
    try { await action(); } catch (e) { error = e.text ?? String(e); }
    busy = false;
  }
  const load = async () => { saved = await api('GET', '/repositories'); };
  act(async () => { await load(); if (can('admin')) keys = await api('GET', '/keys'); });
  // Files of the computer, each with its path. A chosen folder is not part of the paths.
  const base64 = (file) => new Promise((done, fail) => {
    const reader = new FileReader();
    reader.onload = () => done(reader.result.slice(reader.result.indexOf(',') + 1)); reader.onerror = () => fail({ text: t('e_unreadable', file.name) });
    reader.readAsDataURL(file);
  });
  async function read(list) {
    const files = [...list].map((file) => ({ file, path: file.webkitRelativePath ? file.webkitRelativePath.split('/').slice(1).join('/') : file.name }))
      .filter((f) => !f.path.split('/').some((p) => p === '.git' || p === '__pycache__' || p === '.DS_Store'));
    if (files.length > 1000 || files.reduce((sum, f) => sum + f.file.size, 0) > 14e6) throw { text: t('e_too_big') };
    return Promise.all(files.map(async (f) => ({ path: f.path, content: await base64(f.file) })));
  }
  const local = (r) => { form = null; error = ''; upload = { id: r?.id ?? 0, name: r?.name ?? '', vault: '', files: [] }; };
  const chosen = (e, other) => { upload.files = [...e.target.files]; document.getElementById(other).value = ''; if (!upload.name && upload.files[0]) upload.name = (upload.files[0].webkitRelativePath.split('/')[0] || upload.files[0].name.replace(/\.ya?ml$/, '')).slice(0, 64); };
  const send = (e) => { e.preventDefault(); act(async () => {
    const files = await read(upload.files);
    let { id } = upload;
    if (id) await api('PUT', `/repositories/${id}/files`, { files });
    else ({ id } = await api('POST', '/repositories/upload', { name: upload.name, vault: upload.vault || null, files }));
    upload = null; await load();
    const now = saved.find((r) => r.id === id);
    if (now.latest !== now.approved) await open(now);
  }); };
  const make = (id = 0) => { form = upload = review = running = null; error = ''; making = { id }; };
  const made = (id) => { making = null; act(async () => { await load(); const now = saved.find((r) => r.id === id); if (now.latest !== now.approved) await open(now); }); };
  const edit = (r) => { if (r?.made) return make(r.id); form = r ? { ...empty, ...$state.snapshot(r), secret: '', vault: '' } : { ...empty, key_id: keys[0]?.id ?? null }; };
  const identify = () => act(async () => { const found = await api('POST', '/repositories/scan', { url: form.url }); form.host_key = found.host_key; form.fingerprint = found.fingerprint; });
  const withSnapshots = $derived(running?.hosts.some((id) => hosts.find((h) => h.id === id)?.integration_id));
  const open = async (r) => { review = null; const read = await api('GET', `/repositories/${r.id}/changes`); review = { ...read, id: r.id, first: !r.approved }; };
  const add = (e) => { e.preventDefault(); act(async () => {
    const { name, url, branch, login, secret, vault, key_id, host_key } = $state.snapshot(form);
    const common = { name, login, key_id: ssh ? key_id : null, secret: secret || null, vault: vault || null };
    if (form.id) { await api('PUT', '/repositories/' + form.id, common); form = null; await load(); return; }
    const { id } = await api('POST', '/repositories', { ...common, url, branch, host_key: ssh ? host_key : '' });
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
    const { id } = await api('POST', `/repositories/${running.id}/run`, { playbook: running.path, hosts: $state.snapshot(running.hosts), check: running.check, snapshot: running.snapshot && !!withSnapshots });
    refresh().catch(() => {}); go('/runs/' + id);
  }); };
  const colour = (line) => (/^\+(?!\+\+)/.test(line) ? 'added' : /^-(?!--)/.test(line) ? 'removed' : /^diff /.test(line) ? 'file' : '');
</script>

<div class="bar"><p><span>{t('playbooks')}</span></p>{#if !can('admin')}{:else if making}{:else if form || upload}<button class="btn" onclick={() => (form = upload = null)}>{t('cancel')}</button>{:else}<button class="btn main" onclick={() => make()}>{t('make_playbook')}</button><button class="btn" onclick={() => local()}>{t('upload_files')}</button><button class="btn" onclick={() => edit()}>{t('add_repository')}</button>{/if}</div>
<div class="grid">
  {#if making}{#key making}<Recipe id={making.id} onsaved={made} onclose={() => (making = null)} />{/key}{/if}
  {#if upload}
    <form class="form pad" onsubmit={send}>
      <p>{t(upload.id ? 'upload_again_text' : 'upload_text', upload.name)}</p>
      <label><span>{t('a_playbook_file')}</span><input id="up-files" type="file" multiple accept=".yml,.yaml" onchange={(e) => chosen(e, 'up-folder')}></label>
      <label><span>{t('or_a_folder')}</span><input id="up-folder" type="file" webkitdirectory onchange={(e) => chosen(e, 'up-files')}><span class="hint">{t('folder_hint')}</span></label>
      {#if !upload.id}
        <label><span>{t('name')}</span><input bind:value={upload.name} required maxlength="64" autocomplete="off"></label>
        <label><span>{t('vault_password')}</span><input bind:value={upload.vault} type="password" autocomplete="new-password"><span class="hint">{t('vault_hint')}</span></label>
      {/if}
      <div class="buttons"><button class="btn main" disabled={busy || !upload.files.length}>{busy ? t('loading') : t('upload')}</button></div>
    </form>
  {/if}
  {#if form}
    <form class="form pad" onsubmit={add}>
      <p>{t('trust_repository')}</p>
      <label><span>{t('name')}</span><input bind:value={form.name} required maxlength="64" autocomplete="off"></label>
      {#if !form.id || form.url}<label><span>{t('repository_url')}</span><input bind:value={form.url} required disabled={!!form.id} maxlength="500" oninput={() => (form.host_key = form.fingerprint = '')} autocomplete="off" spellcheck="false" placeholder="https://git.example.com/team/playbooks.git"></label>
      <label><span>{t('branch')}</span><input bind:value={form.branch} disabled={!!form.id} maxlength="200" autocomplete="off" spellcheck="false"><span class="hint">{t('branch_hint')}</span></label>{/if}
      {#if ssh}
        <label><span>{t('git_key')}</span><select bind:value={form.key_id} required>{#each keys as k (k.id)}<option value={k.id}>{k.name}</option>{/each}</select><span class="hint">{t('git_key_hint')}</span></label>
        {#if !form.id}
          {#if form.fingerprint}<code class="code">{form.fingerprint}</code><p class="hint">{t('git_identity_hint')}</p>{/if}
          <div class="buttons"><button type="button" class="btn" disabled={busy} onclick={identify}>{t(form.fingerprint ? 'read_again' : 'read_identity')}</button></div>
        {/if}
      {:else if !form.id || form.url}
      <label><span>{t('git_login')}</span><input bind:value={form.login} maxlength="100" autocomplete="off" spellcheck="false"></label>
      <label><span>{t('git_token')}</span><input bind:value={form.secret} type="password" autocomplete="new-password"><span class="hint">{t(form.has_secret ? 'saved_blank' : 'git_token_hint')}</span></label>
      {/if}
      <label><span>{t('vault_password')}</span><input bind:value={form.vault} type="password" autocomplete="new-password"><span class="hint">{t(form.has_vault ? 'saved_blank' : 'vault_hint')}</span></label>
      <div class="buttons"><button class="btn main" disabled={busy || (ssh && !form.id && !form.host_key)}>{busy ? t('loading') : t('save')}</button></div>
    </form>
  {/if}
  {#if error}<p class="none error" role="alert">{error}</p>{/if}
  {#if saved && !saved.length && !form && !upload && !making}<p class="none">{t('no_repositories')}</p>{/if}
  {#each saved ?? [] as r (r.id)}
    <div class="group repo">
      <div><b>{r.name}</b><span title={r.url}>{r.url || t(r.made ? 'made_here' : 'uploaded')}{r.branch && `, ${r.branch}`}</span></div>
      {#if can('admin')}{#if r.latest !== r.approved && review?.id !== r.id}<button class="btn main" disabled={busy} onclick={() => act(() => open(r))}>{t('review_changes')}</button>{/if}
      <button class="btn" onclick={() => edit(r)}>{t('edit')}</button>
      {#if !r.made}<button class="btn" disabled={busy} onclick={() => (r.url ? check(r) : local(r))}>{t(r.url ? 'look_for_changes' : 'upload_version')}</button>{/if}
      <button class="btn red" onclick={() => (deleting = r)}>{t('delete')}</button>{/if}
      <p class="low">{r.approved ? t('approved_version', short(r.approved)) : t('nothing_approved')}{r.approved && r.latest !== r.approved ? ' ' + t('newer_version', short(r.latest)) : ''} {r.needs.length ? t('comes_with', r.needs.join(', ')) : ''} {r.made ? '' : t(r.url ? 'looked' : 'uploaded_on', when(r.checked))}</p>
    </div>
    {#if review?.id === r.id}
      <section class="pad review">
        <p>{t(review.first ? 'review_first' : 'review_next', short(review.commit))}</p>
        {#if review.commits.length}<ul>{#each review.commits as line}<li>{line}</li>{/each}</ul>{/if}
        {#if review.truncated}<p class="error">{t('diff_cut')}</p>{/if}
        <!-- svelte-ignore a11y_no_noninteractive_tabindex -->
        <pre tabindex="0" aria-label={t('review_changes')}>{#each review.diff.split('\n') as line}<span class={colour(line)}>{line + '\n'}</span>{/each}</pre>
        {#if review.needs.length}<p>{t('review_needs', review.needs.join(', '))}</p>{/if}
        <p>{t('approve_warning')}</p>
        <div class="buttons"><button class="btn main" disabled={busy} onclick={approve}>{t(busy ? 'loading' : 'approve')}</button><button class="btn" onclick={() => (review = null)}>{t('close')}</button></div>
      </section>
    {/if}
    {#if r.approved && !r.playbooks.length}<p class="none">{t('no_playbooks')}</p>{/if}
    {#each r.playbooks as path}
      <div class="row"><span>{path}</span><button class="btn" onclick={() => (running = running?.id === r.id && running.path === path ? null : { id: r.id, made: r.made, path, hosts: [], check: true, snapshot: true })}>{t('run_it')}</button></div>
      {#if running?.id === r.id && running.path === path}
        <form class="form pad" onsubmit={run}>
          <fieldset><legend>{t('which_hosts')}</legend><label class="check all"><input type="checkbox" disabled={!everyone.length} checked={everyone.length > 0 && everyone.every((id) => running.hosts.includes(id))} indeterminate={running.hosts.length > 0 && !everyone.every((id) => running.hosts.includes(id))} onchange={(e) => (running.hosts = e.target.checked ? everyone : [])}>{t('everyone')}</label>{#each hosts as h (h.id)}<label class="check" title={running.made && h.system !== 'linux' ? t('made_linux') : h.tags.join(', ')}><input type="checkbox" value={h.id} bind:group={running.hosts} disabled={!able(h)}>{h.name}</label>{/each}</fieldset>
          {#if !running.made}<p class="hint">{t('groups_hint')}</p>{/if}
          <label class="check"><input type="checkbox" bind:checked={running.check}>{t('simulate')}</label>
          <p class="hint">{t(running.made ? 'made_simulate' : 'simulate_hint')}</p>
          {#if !running.check}
            {#if withSnapshots}<label class="check"><input type="checkbox" bind:checked={running.snapshot}>{t('snapshot_first')}</label>{/if}
            {#if !withSnapshots || !running.snapshot}<p>{t('no_snapshot_playbook')}</p>{/if}
          {/if}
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
  .all{flex-basis:100%}
  fieldset{border:0;margin:0;padding:0;display:flex;flex-wrap:wrap;gap:6px 14px}legend{padding:0 0 6px;color:var(--mid)}
</style>
