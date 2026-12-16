<script>
  // Who did what. It can be looked up, downloaded, and sent to another server.
  import { api, app, t, when, who } from './app.svelte.js';
  import { texts } from './i18n.js';
  let rows = $state([]), options = $state({ users: [], actions: [] }), user = $state(''), action = $state(''), text = $state(''), days = $state(0), end = $state(true), error = $state('');
  let sending = $state(null), done = $state(false), busy = $state(false), open = $state(false);
  const asked = () => new URLSearchParams(Object.entries({ user, action, text: text.trim(), since: days ? Math.floor(Date.now() / 1000 - days * 86400) : '' }).filter(([, v]) => v));
  let turn = 0;
  async function load(more) {
    const mine = ++turn, query = asked();
    if (more) query.set('before', rows.at(-1).id);
    try { const next = await api('GET', '/audit?' + query); if (mine !== turn) return; rows = more ? [...rows, ...next] : next; end = next.length < 100; error = ''; } catch (e) { error = e.text; }
  }
  $effect(() => { void [user, action, text, days]; const wait = setTimeout(load, 200); return () => clearTimeout(wait); });
  api('GET', '/audit/options').then((o) => (options = o), () => {});
  api('GET', '/audit/forward').then((f) => { sending = f; }, () => {});
  const said = (name) => (texts['a_' + name] ? t('a_' + name) : name);
  async function download() {
    try {
      const file = await api('GET', '/audit/export?' + asked(), undefined, true);
      const link = Object.assign(document.createElement('a'), { href: URL.createObjectURL(file), download: `${app.project}-audit-${new Date().toISOString().slice(0, 10)}.csv` });
      link.click(); setTimeout(() => URL.revokeObjectURL(link.href), 10000);
    } catch (e) { error = e.text; }
  }
  async function save(e) {
    e.preventDefault(); busy = true; done = false; error = '';
    try { const { error: _, ...body } = $state.snapshot(sending); await api('PUT', '/audit/forward', body); done = true; } catch (x) { error = x.text; }
    busy = false;
  }
</script>

<div class="tools">
  <input type="search" bind:value={text} placeholder={t('filter_audit')} aria-label={t('filter_audit')} autocomplete="off" spellcheck="false">
  <select bind:value={user} aria-label={t('user')}><option value="">{t('any_user')}</option>{#each options.users as x}<option value={x}>{who(x)}</option>{/each}</select>
  <select bind:value={action} aria-label={t('action')}><option value="">{t('any_action')}</option>{#each options.actions as x}<option value={x}>{said(x)}</option>{/each}</select>
  <select bind:value={days} aria-label={t('when')}>{#each [0, 1, 7, 30, 90] as n}<option value={n}>{n ? t('last_days', n) : t('any_date')}</option>{/each}</select>
  <button class="btn" onclick={download}>{t('download_csv')}</button>
  <button class="btn" aria-expanded={open} onclick={() => (open = !open)}>{t('send_away')}</button>
</div>
{#if error}<p class="pad error" role="alert">{error}</p>{/if}
{#if open && sending}
  <form class="form pad" onsubmit={save}>
    <p class="hint">{t('send_away_hint')}</p>
    <label class="check"><input type="checkbox" bind:checked={sending.enabled}>{t('send_away_on')}</label>
    <label><span>{t('server')}</span><input bind:value={sending.host} required={sending.enabled} maxlength="253" placeholder="logs.example.com" spellcheck="false"></label>
    <label><span>{t('port')}</span><input type="number" min="1" max="65535" required bind:value={sending.port}></label>
    <label><span>{t('protocol')}</span><select bind:value={sending.protocol} onchange={() => (sending.port = sending.protocol === 'tls' ? 6514 : 514)}><option value="udp">UDP</option><option value="tcp">TCP</option><option value="tls">TLS</option></select></label>
    {#if sending.error}<p class="error">{sending.error}</p>{/if}
    <div class="buttons"><button class="btn main" disabled={busy}>{busy ? t('testing') : t('save')}</button>{#if done}<span class="good" role="status">{t('saved')}</span>{/if}</div>
  </form>
{/if}
<div class="grid">
  {#each rows as entry (entry.id)}<p class="entry"><span class="low">{when(entry.time)}</span><span>{said(entry.action)}</span><span class="mid">{who(entry.user)}{entry.target && ', ' + entry.target}</span><span class="low">{entry.address}</span></p>
  {:else}<p class="none">{t('none_filtered')}</p>{/each}
  {#if !end}<p class="none"><button class="btn" onclick={() => load(true)}>{t('more')}</button></p>{/if}
</div>

<style>
  .tools{display:flex;flex-wrap:wrap;gap:8px;padding:10px 18px;border-bottom:1px solid var(--line)}.tools select{width:auto;max-width:210px;height:28px}.tools input{width:220px;height:28px}
  .pad{padding:14px 18px}.form{border-bottom:1px solid var(--line)}
  .entry{display:grid;grid-template-columns:120px minmax(150px,250px) minmax(0,1fr) auto;gap:10px;padding:8px 18px;border-bottom:1px solid var(--line);overflow-wrap:anywhere;font-weight:400}
  :global(.touch) .tools :is(select,input){height:42px}:global(.phone) .tools input{width:100%}:global(.phone) .tools select{flex:1 1 40%;max-width:none}
  :global(.phone) .entry{grid-template-columns:minmax(0,1fr) auto;gap:0 10px}:global(.phone) .entry span:first-child{grid-column:2;grid-row:1}:global(.phone) .entry span:nth-child(3){grid-column:1/-1}:global(.phone) .entry span:last-child{display:none}
</style>
