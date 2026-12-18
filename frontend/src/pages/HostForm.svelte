<script>
  import { api, app, go, refresh, t, tr } from '../lib/app.svelte.js';
  import Copy from '../lib/Copy.svelte';
  import System from '../lib/System.svelte';
  import { names } from '../lib/systems.js';
  let { id = null } = $props();
  let keys = $state([]), error = $state(''), busy = $state(''), found = $state(null), failed = $state('');
  let savedId = $state(id), hadPassword = $state(false), savedKey = $state('');
  let host = $state({ system: 'linux', icon: '', name: '', address: '', port: 22, user: 'root', key_id: null, host_key: '', critical: false, is_self: false, often_off: false, depends: [], checks: [], policy_id: null, integration_id: null, snapshot_ref: '', backup: '' });
  let policies = $state([]), integrations = $state([]), guests = $state([]);
  let tags = $state(''), sudo = $state(''), removeSudo = $state(false), accepted = $state(false);

  const others = $derived((app.hosts ?? []).filter((h) => h.id !== savedId));
  const key = $derived(keys.find((k) => k.id === host.key_id));
  const os = $derived((savedId && app.hosts?.find((h) => h.id === savedId && h.system === host.system)?.os) || {});
  const icons = [...Object.entries(names), ...app.platforms.map((p) => [p.id, p.name])].sort((a, b) => a[1].localeCompare(b[1]));
  const windows = $derived(host.system === 'windows');
  const command = $derived(key && (windows ? forWindows(key.public) : `mkdir -p ~/.ssh && chmod 700 ~/.ssh && echo '${key.public}' >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys`));
  // Groups by their number: their names change with the language of Windows.
  const forWindows = (text) => `Get-WindowsCapability -Online -Name OpenSSH.Server* | Where-Object State -ne Installed | Add-WindowsCapability -Online
if (!(Test-Path HKLM:\\SOFTWARE\\OpenSSH)) { New-Item HKLM:\\SOFTWARE\\OpenSSH | Out-Null }
New-ItemProperty HKLM:\\SOFTWARE\\OpenSSH -Name DefaultShell -Force -Value "$env:windir\\System32\\WindowsPowerShell\\v1.0\\powershell.exe" | Out-Null
Set-Service sshd -StartupType Automatic; Start-Service sshd
if (Get-NetFirewallRule -Name OpenSSH-Server-In-TCP -ErrorAction SilentlyContinue) { Set-NetFirewallRule -Name OpenSSH-Server-In-TCP -Enabled True -Profile Any } else { New-NetFirewallRule -Name OpenSSH-Server-In-TCP -DisplayName 'OpenSSH Server (sshd)' -Direction Inbound -Protocol TCP -LocalPort 22 -Action Allow -Profile Any | Out-Null }
$f = "$env:ProgramData\\ssh\\administrators_authorized_keys"
Add-Content $f -Encoding ascii -Value '${text}'
icacls $f /inheritance:r /grant '*S-1-5-32-544:F' '*S-1-5-18:F'`;
  function systemChanged() {
    if (windows && host.user === 'root') host.user = 'Administrator';
    if (!windows && host.user === 'Administrator') host.user = 'root';
    if (windows) host.checks = host.checks.filter((c) => c.type !== 'container');
  }
  const keyFile = (text) => ({ 'ssh-ed25519': 'ed25519', 'ssh-rsa': 'rsa' }[text.split(' ')[0]] ?? 'ecdsa');
  const changed = $derived(found && savedKey && found.host_key !== savedKey);
  const kinds = { service: 'name', tcp: 'port', http: 'url', container: 'name' };

  async function load() {
    try {
      keys = await api('GET', '/keys');
      policies = await api('GET', '/policies');
      integrations = (await api('GET', '/integrations')).saved;
      if (id) {
        if (!app.hosts) await refresh();
        const h = app.hosts.find((x) => x.id === id);
        if (!h) return go('/hosts');
        for (const name of Object.keys(host)) host[name] = $state.snapshot(h[name]);
        tags = h.tags.join(', '); hadPassword = h.has_sudo_password; savedKey = h.host_key;
        found = { host_key: h.host_key, fingerprint: h.fingerprint }; accepted = true;
      } else host.key_id = keys[0]?.id ?? null;
    } catch (e) { error = e.text; }
  }
  load().then(() => host.integration_id && loadGuests());
  const loadGuests = () => work('guests', async () => {
    guests = [];
    if (!host.integration_id) { host.snapshot_ref = ''; return; }
    guests = await api('GET', `/integrations/${host.integration_id}/guests`);
    // Only a suggestion, when the name is the same.
    if (!guests.some((g) => g.ref === host.snapshot_ref) && !savedId) host.snapshot_ref = guests.find((g) => g.name === host.name)?.ref ?? '';
  });

  async function work(what, action) {
    busy = what; error = '';
    try { await action(); } catch (e) { error = e.text; }
    busy = '';
  }
  const createKey = () => work('key', async () => {
    let name = app.project, n = 1;
    while (keys.some((k) => k.name.toLowerCase() === name)) name = `${app.project}-${++n}`;
    const created = await api('POST', '/keys', { name });
    keys = await api('GET', '/keys');
    host.key_id = created.id;
  });
  const scan = () => work('scan', async () => {
    found = await api('POST', '/hosts/scan', { address: host.address, port: +host.port });
    accepted = found.host_key === savedKey;
  });
  // The fingerprint belongs to an address: another address needs another one.
  function moved() { found = null; accepted = false; }

  async function save(e) {
    e.preventDefault();
    failed = '';
    await work('save', async () => {
      const body = { ...$state.snapshot(host), port: +host.port, host_key: found.host_key,
        tags: tags.split(',').map((x) => x.trim()).filter(Boolean),
        checks: host.checks.map((c) => ({ ...c, ...(c.type === 'tcp' ? { port: +c.port } : {}) })),
        sudo_password: windows ? '' : sudo || (removeSudo || !hadPassword ? '' : null) };
      if (savedId) await api('PUT', `/hosts/${savedId}`, body);
      else savedId = (await api('POST', '/hosts', body)).id;
      hadPassword = body.sudo_password === null || !!sudo; sudo = ''; savedKey = found.host_key;
      const result = await api('POST', `/hosts/${savedId}/test`);
      await refresh();
      if (result.ok) go('/hosts/' + savedId);
      else failed = tr(result.message);
    });
  }
</script>

<div class="bar"><p><a href="#/hosts">{t('hosts')}</a> / <span>{id ? host.name : t('add_host')}</span></p></div>
<div class="page">
  <form class="form" onsubmit={save}>
    <section>
      <h2>{t('form_server')}</h2>
      <label><span>{t('name')}</span><input bind:value={host.name} required maxlength="64" pattern="[A-Za-z0-9_][A-Za-z0-9_.\-]*" title={t('name_hint')} autocomplete="off" spellcheck="false"></label>
      <label><span>{t('system')}</span><select bind:value={host.system} onchange={systemChanged}><option value="linux">Linux</option><option value="windows">Windows Server</option></select></label>
      <label><span>{t('icon')}</span><span class="icon"><System host={{ ...host, os }} size={20} /><select bind:value={host.icon}><option value="">{t('icon_auto')}</option>{#each icons as [value, label]}<option {value}>{label}</option>{/each}</select></span><span class="hint">{t('icon_hint')}</span></label>
      <div class="two">
        <label><span>{t('address')}</span><input bind:value={host.address} oninput={moved} required autocomplete="off" spellcheck="false"></label>
        <label><span>{t('port')}</span><input bind:value={host.port} oninput={moved} type="number" min="1" max="65535" required></label>
      </div>
    </section>
    <section>
      <h2>{t('form_access')}</h2>
      <label><span>{t('user')}</span><input bind:value={host.user} required autocomplete="off" spellcheck="false"><span class="hint">{t(windows ? 'user_hint_windows' : 'user_hint')}</span></label>
      <div class="field"><span>{t('key')}</span>
        <div class="buttons">
          {#if keys.length}<select bind:value={host.key_id} aria-label={t('key')}>{#each keys as k (k.id)}<option value={k.id}>{k.name}</option>{/each}</select>{/if}
          <button type="button" class="btn" disabled={busy} onclick={createKey}>{t('new_key')}</button>
        </div>
      </div>
      {#if command}<p class="mid">{windows ? t('authorize_windows') : t('authorize', host.user || 'root')}</p><Copy text={command} />{/if}
      {#if host.user !== 'root' && !windows}
        <label><span>{t('sudo_password')}</span><input bind:value={sudo} type="password" disabled={removeSudo} autocomplete="new-password" placeholder={hadPassword ? t('sudo_saved') : ''}><span class="hint">{t('sudo_hint')}</span></label>
        {#if hadPassword}<label class="check"><input type="checkbox" bind:checked={removeSudo}>{t('sudo_remove')}</label>{/if}
      {/if}
    </section>
    <section>
      <h2>{t('form_identity')}</h2>
      {#if found}
        <code class="code">{found.fingerprint}</code>
        <p class="hint">{t('identity_hint')}</p>
        <Copy text={windows ? `ssh-keygen -lf $env:ProgramData\\ssh\\ssh_host_${keyFile(found.host_key)}_key.pub` : `ssh-keygen -lf /etc/ssh/ssh_host_${keyFile(found.host_key)}_key.pub`} />
        {#if changed}<p class="error">{t('identity_changed')}</p>{/if}
        <label class="check"><input type="checkbox" bind:checked={accepted} required>{t('identity_ok')}</label>
      {/if}
      <div class="buttons"><button type="button" class="btn" disabled={busy || !host.address} onclick={scan}>{busy === 'scan' ? t('testing') : found ? t('read_again') : t('read_identity')}</button></div>
    </section>
    <section>
      <h2>{t('form_health')}</h2>
      <p class="hint">{t('health_hint')}</p>
      {#each host.checks as check, i}
        <div class="checkrow">
          <select value={check.type} aria-label={t('form_health')} onchange={(e) => (host.checks[i] = { type: e.target.value, [kinds[e.target.value]]: '' })}>
            {#each Object.keys(kinds).filter((k) => !windows || k !== 'container') as kind}<option value={kind}>{t(windows && kind === 'service' ? 'check_service_windows' : 'check_' + kind)}</option>{/each}
          </select>
          <input bind:value={check[kinds[check.type]]} required aria-label={t('check_' + check.type)} spellcheck="false" autocomplete="off"
            type={check.type === 'tcp' ? 'number' : check.type === 'http' ? 'url' : 'text'} placeholder={{ service: windows ? 'W3SVC' : 'nginx', tcp: '5432', http: 'http://127.0.0.1/', container: 'web' }[check.type]}>
          <button type="button" class="btn" onclick={() => host.checks.splice(i, 1)}>{t('remove')}</button>
          {#if check.type === 'http'}<input class="contains" value={check.contains ?? ''} oninput={(e) => { if (e.target.value) check.contains = e.target.value; else delete check.contains; }}
            maxlength="200" placeholder={t('contains')} aria-label={t('contains')} autocomplete="off">{/if}
        </div>
      {/each}
      <div class="buttons"><button type="button" class="btn" onclick={() => host.checks.push({ type: 'service', name: '' })}>{t('add_check')}</button></div>
    </section>
    <section>
      <h2>{t('form_recovery')}</h2>
      {#if integrations.length}
        <label><span>{t('integration')}</span><select bind:value={host.integration_id} onchange={loadGuests}><option value={null}>{t('no_snapshots')}</option>{#each integrations as i}<option value={i.id}>{i.name}</option>{/each}</select></label>
        {#if host.integration_id}<label><span>{t('guest')}</span><select bind:value={host.snapshot_ref} required><option value="" disabled>{busy === 'guests' ? t('loading') : t('choose_guest')}</option>
          {#if host.snapshot_ref && !guests.some((g) => g.ref === host.snapshot_ref)}<option value={host.snapshot_ref}>{host.snapshot_ref}</option>{/if}
          {#each guests as g (g.ref)}<option value={g.ref}>{g.name}, {g.detail}</option>{/each}</select><span class="hint">{t('guest_hint')}</span></label>{/if}
      {:else}<p class="hint">{t('recovery_hint')} <a class="link" href="#/integrations">{t('integrations')}</a></p>{/if}
      <label><span>{t('backup')}</span><input bind:value={host.backup} maxlength="1000" autocomplete="off" spellcheck="false" placeholder={windows ? 'restic backup C:\\Data' : 'restic backup /etc /srv'}><span class="hint">{t(windows ? 'backup_hint_windows' : 'backup_hint')}</span></label>
      <label><span>{t('policy')}</span><select value={host.policy_id ?? 1} onchange={(e) => (host.policy_id = +e.target.value)}>{#each policies as p}<option value={p.id}>{p.id === 1 && p.name === 'Default' ? t('default_policy') : p.name}</option>{/each}</select></label>
    </section>
    <section>
      <label><span>{t('tags')}</span><input bind:value={tags} autocomplete="off"><span class="hint">{t('tags_hint')}</span></label>
      <label class="check"><input type="checkbox" bind:checked={host.critical}>{t('is_critical')}</label>
      <label class="check"><input type="checkbox" bind:checked={host.is_self}>{t('is_self')}</label>
      <label class="check"><input type="checkbox" bind:checked={host.often_off}>{t('often_off')}</label>
      {#if host.often_off}<p class="hint">{t('often_off_hint')}</p>{/if}
      {#if others.length}<details open={host.depends.length > 0}><summary>{t('depends')}</summary><div><p class="hint">{t('depends_hint')}</p>
        <fieldset>{#each others as h (h.id)}<label class="check"><input type="checkbox" value={h.id} bind:group={host.depends}>{h.name}</label>{/each}</fieldset></div></details>{/if}
    </section>
    {#if error}<p class="error" role="alert">{error}</p>{/if}
    {#if failed}<p class="error" role="alert">{t('saved_failed')} {failed}</p>{/if}
    <div class="buttons">
      <button class="btn main" disabled={busy || !found || !accepted || !host.key_id}>{busy === 'save' ? t('testing') : t('save_test')}</button>
      <a class="btn" href="#/hosts">{savedId ? t('back_hosts') : t('cancel')}</a>
    </div>
  </form>
</div>

<style>
  .icon{display:flex;align-items:center;gap:10px}
  .checkrow{display:grid;grid-template-columns:150px minmax(0,1fr) auto;gap:8px}
  .checkrow .btn{height:32px}
  .contains{grid-column:2}
  .link{text-decoration:underline}fieldset{border:0;margin:0;padding:0;display:flex;flex-wrap:wrap;gap:6px 14px}
  select{width:auto}
  :global(.touch) .checkrow .btn{height:46px}
  :global(.phone) .checkrow{grid-template-columns:minmax(0,1fr) auto}:global(.phone) .checkrow input{grid-row:2;grid-column:1/-1}:global(.phone) .checkrow .contains{grid-row:3}
</style>
