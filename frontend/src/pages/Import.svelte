<script>
  // Several hosts at once. Each one is added like any other: its fingerprint has to be confirmed too.
  import { api, app, refresh, t, tr } from '../lib/app.svelte.js';
  import Copy from '../lib/Copy.svelte';
  let integrations = $state([]), keys = $state([]), policies = $state([]), source = $state('file'), text = $state('');
  let found = $state(null), error = $state(''), busy = $state(''), user = $state('root'), key = $state(null), policy = $state(1), sudo = $state(''), extra = $state('');
  let accepted = $state(false);
  Promise.all([api('GET', '/integrations'), api('GET', '/keys'), api('GET', '/policies')]).then(([i, k, p]) => { integrations = i.saved; keys = k; key = k[0]?.id ?? null; policies = p; }, (e) => (error = e.text));
  const chosen = $derived((found ?? []).filter((h) => h.wanted && !h.done));
  const read = $derived(chosen.filter((h) => h.host_key));
  const left = $derived(chosen.filter((h) => !h.host_key));
  async function work(what, action) { busy = what; error = ''; try { await action(); } catch (e) { error = e.text ?? String(e); } busy = ''; }
  const look = () => work('look', async () => {
    const list = await api('POST', '/hosts/import', source === 'file' ? { text } : { integration_id: +source });
    found = list.map((h) => ({ ...h, wanted: !h.exists && !!h.address && h.running, host_key: '', fingerprint: '', note: '', done: false }));
    accepted = false;
  });
  async function file(e) { const f = e.target.files[0]; if (f) text = await f.text(); }
  // A few at a time: those that are off take long to give up.
  async function each(list, action) {
    const waiting = [...list];
    await Promise.all(Array.from({ length: 5 }, async () => { while (waiting.length) await action(waiting.shift()); }));
  }
  const scan = () => work('scan', async () => {
    accepted = false;
    await each(left, async (h) => {
      h.note = t('testing');
      try { Object.assign(h, await api('POST', '/hosts/scan', { address: h.address, port: +h.port }), { note: '' }); } catch (e) { h.note = e.text; }
    });
  });
  const add = () => work('add', async () => {
    await each(read, async (h) => {
      const windows = h.system === 'windows', tags = [...h.tags, ...extra.split(',')].map((x) => x.trim()).filter(Boolean);
      h.note = t('testing');
      try {
        const { id } = await api('POST', '/hosts', { name: h.name, address: h.address, port: +h.port, system: h.system, user: h.user || (windows && user === 'root' ? 'Administrator' : user), key_id: key,
          host_key: h.host_key, sudo_password: windows ? '' : sudo, tags, policy_id: policy === 1 ? null : policy, integration_id: h.integration_id ?? null, snapshot_ref: h.ref });
        h.done = true;
        const tried = await api('POST', `/hosts/${id}/test`);
        h.note = tried.ok ? t('added') : `${t('added')}. ${tr(tried.message)}`;
      } catch (e) { h.note = (h.done ? t('added') + '. ' : '') + e.text; }
    });
    await refresh();
  });
</script>

<div class="bar"><p><a href="#/hosts">{t('hosts')}</a> / <span>{t('import_hosts')}</span></p></div>
<div class="page">
  <div class="form">
    <label><span>{t('import_from')}</span><select bind:value={source} onchange={() => (found = null)}><option value="file">{t('import_file')}</option>{#each integrations as i (i.id)}<option value={i.id}>{i.name}</option>{/each}</select></label>
    {#if source === 'file'}
      <label><span>{t('choose_file')}</span><input type="file" class="pick" onchange={file}></label>
      <label><span>{t('or_paste')}</span><textarea bind:value={text} spellcheck="false" placeholder={'[web]\nweb1 ansible_host=192.0.2.10\nweb2 ansible_host=192.0.2.11'}></textarea><span class="hint">{t('import_hint')}</span></label>
    {:else}<p class="hint">{t('import_platform_hint')}</p>{/if}
    <div class="buttons"><button class="btn" class:main={!found} disabled={busy || source === 'file' && !text.trim()} onclick={look}>{t(busy === 'look' ? 'loading' : 'look_hosts')}</button></div>
    {#if error}<p class="error" role="alert">{error}</p>{/if}
  </div>
  {#if found}
    <div class="list">
      <div class="line cols"><input type="checkbox" aria-label={t('select_all')} checked={chosen.length > 0 && found.every((h) => h.wanted || h.exists || h.done)} onchange={(e) => found.forEach((h) => { if (!h.exists && !h.done) h.wanted = e.target.checked; })}><span>{t('name')}</span><span>{t('address')}</span><span>{t('identity_short')}</span></div>
      {#each found as h (h.name + h.ref + h.address)}
        <div class="line" class:low={h.exists}>
          <input type="checkbox" aria-label={t('select', h.name)} disabled={h.exists || h.done || !!busy} bind:checked={h.wanted}>
          <span><input aria-label={t('name')} bind:value={h.name} disabled={h.exists || h.done} maxlength="64" spellcheck="false"><span class="low">{[h.detail, h.system === 'windows' ? 'Windows' : '', h.user, h.tags.join(', '), h.running ? '' : t('s_offline')].filter(Boolean).join(' · ')}</span></span>
          <span><input aria-label={t('address')} bind:value={h.address} oninput={() => { h.host_key = ''; h.fingerprint = ''; }} disabled={h.exists || h.done} placeholder={t('no_address')} spellcheck="false"></span>
          <span class="seen">{#if h.exists}{t('already_here')}{:else}{#if h.fingerprint && !h.done}<code>{h.fingerprint}</code>{/if}{#if h.note}<span class:good={h.done} class:mid={!h.done}>{h.note}</span>{/if}{/if}</span>
        </div>
      {/each}
    </div>
    <div class="form">
      {#if !keys.length}<p class="error">{t('import_no_key')} <a class="link" href="#/keys">{t('keys')}</a></p>
      {:else}
        <div class="pairs">
          <label><span>{t('user')}</span><input bind:value={user} autocomplete="off" spellcheck="false"></label>
          <label><span>{t('key')}</span><select bind:value={key}>{#each keys as k (k.id)}<option value={k.id}>{k.name}</option>{/each}</select></label>
          <label><span>{t('policy')}</span><select bind:value={policy}>{#each policies as p (p.id)}<option value={p.id}>{p.id === 1 && p.name === 'Default' ? t('default_policy') : p.name}</option>{/each}</select></label>
          <label><span>{t('tags_more')}</span><input bind:value={extra} autocomplete="off"></label>
          {#if user !== 'root'}<label><span>{t('sudo_password')}</span><input type="password" bind:value={sudo} autocomplete="new-password"></label>{/if}
        </div>
        <p class="hint">{t('import_key_hint')}</p>
        {#if key}<Copy text={`mkdir -p ~/.ssh && chmod 700 ~/.ssh && echo '${keys.find((k) => k.id === key)?.public}' >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys`} />{/if}
        {#if read.length}<p class="hint">{t('import_identity')}</p><Copy text="for f in /etc/ssh/ssh_host_*_key.pub; do ssh-keygen -lf $f; done" />
          <label class="check"><input type="checkbox" bind:checked={accepted}>{t('identity_ok_all', read.length)}</label>{/if}
        <div class="buttons">
          {#if left.length}<button class="btn" class:main={!read.length} disabled={!!busy} onclick={scan}>{busy === 'scan' ? t('testing') : t('read_identities', left.length)}</button>{/if}
          {#if read.length}<button class="btn main" disabled={!!busy || !accepted || !key} onclick={add}>{busy === 'add' ? t('testing') : t('add_these', read.length)}</button>{/if}
          <a class="btn" href="#/hosts">{t('back_hosts')}</a>
        </div>
      {/if}
    </div>
  {/if}
</div>

<style>
  .pick{height:auto;padding:6px}.link{text-decoration:underline}
  .list{margin:22px -18px;border-top:1px solid var(--line)}
  .line{display:grid;grid-template-columns:18px minmax(0,1fr) minmax(0,.8fr) minmax(0,1.4fr);gap:4px 14px;align-items:center;padding:8px 18px;border-bottom:1px solid var(--line)}
  .line>span{display:grid;gap:3px;overflow-wrap:anywhere}.line.cols{position:static}.seen code{font-size:12px}
  .pairs{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px}
  :global(.phone) .line{grid-template-columns:26px minmax(0,1fr)}:global(.phone) .line>span{grid-column:2}:global(.phone) .line.cols{display:none}
</style>
