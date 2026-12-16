<script>
  // A name with HTTPS, through the reverse proxy a person already has.
  import { api, app, t } from './app.svelte.js';
  import Copy from './Copy.svelte';
  let data = $state(null), domain = $state(''), kind = $state('npm'), error = $state(''), busy = $state(false);
  // As the proxy reaches this machine: at first, as the browser does now.
  let address = $state(location.hostname), port = $state(location.protocol === 'http:' && location.port || '8080');
  const load = async () => { data = await api('GET', '/domain'); domain = data.domain; if (location.hostname === domain) address = ''; };
  async function act(action) {
    error = ''; busy = true;
    try { await action(); } catch (e) { error = e.text; }
    busy = false;
  }
  act(load);
  const save = (e) => { e.preventDefault(); act(async () => { await api('PUT', '/domain', { domain }); await load(); }); };
  const local = $derived(['localhost', '127.0.0.1', '[::1]', ''].includes(address));
  const target = $derived(`${address || 'SERVER'}:${port}`);
  const name = $derived(app.project.toLowerCase());
  const kinds = { npm: 'Nginx Proxy Manager', traefik: 'Traefik', caddy: 'Caddy', nginx: 'nginx' };
  const text = $derived({
    traefik: `http:
  routers:
    ${name}:
      rule: Host(\`${data?.domain}\`)
      entryPoints: [websecure]
      service: ${name}
      tls:
        certResolver: letsencrypt
  services:
    ${name}:
      loadBalancer:
        servers:
          - url: http://${target}`,
    caddy: `${data?.domain} {
    reverse_proxy ${target}
}`,
    nginx: `server {
    listen 443 ssl;
    server_name ${data?.domain};
    ssl_certificate     /etc/letsencrypt/live/${data?.domain}/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/${data?.domain}/privkey.pem;
    client_max_body_size 20m;
    location / {
        proxy_pass http://${target};
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 1h;
    }
}`,
  }[kind]);
</script>

<form class="form" onsubmit={save}>
  <h2>{t('domain')}</h2>
  <p class="hint">{t('domain_hint')}</p>
  <label><span>{t('domain_name')}</span><input bind:value={domain} maxlength="253" autocomplete="off" spellcheck="false" placeholder="{name || 'app'}.example.com"></label>
  <div class="buttons"><button class="btn" disabled={busy}>{t('save')}</button></div>
</form>
{#if error}<p class="error" role="alert">{error}</p>{/if}
{#if data?.domain}
  {#if data.arrived && data.trusted}
    <p class={data.https ? 'good' : 'error'}>{t(data.https ? 'domain_works' : 'domain_no_https', data.peer)}</p>
  {:else if data.arrived}
    <p>{t('trust_proxy_text', data.peer)}</p>
    <div class="buttons"><button class="btn main" disabled={busy} onclick={() => act(async () => { await api('POST', '/domain/trust'); await load(); })}>{t('trust_proxy')}</button></div>
  {:else}
    <label><span>{t('your_proxy')}</span><select bind:value={kind}>{#each Object.entries(kinds) as [code, label]}<option value={code}>{label}</option>{/each}</select></label>
    <label><span>{t('address_for_proxy')}</span><input bind:value={address} autocomplete="off" spellcheck="false"><span class="hint">{t('address_for_proxy_hint')}</span></label>
    <label><span>{t('port')}</span><input bind:value={port} inputmode="numeric" maxlength="5"></label>
    {#if local}<p class="hint">{t('only_local')}</p>{/if}
    {#if kind === 'npm'}
      <p>{t('npm_steps')}</p>
      <dl><dt>Domain Names</dt><dd>{data.domain}</dd><dt>Scheme</dt><dd>http</dd><dt>Forward Hostname / IP</dt><dd>{address || 'SERVER'}</dd><dt>Forward Port</dt><dd>{port}</dd>
        <dt>SSL</dt><dd>Request a new SSL Certificate, Force SSL</dd></dl>
    {:else}
      <p>{t('copy_to_proxy', kinds[kind])}</p>
      <Copy {text} />
      {#if kind === 'traefik'}<p class="hint">{t('traefik_hint')}</p>{/if}
    {/if}
    <p>{t('then_open')} <a href="https://{data.domain}/#/settings/system">https://{data.domain}</a></p>
  {/if}
{/if}

<style>a{text-decoration:underline}dl{display:grid;grid-template-columns:auto minmax(0,1fr);gap:4px 14px;margin:0}dt{color:var(--mid)}dd{margin:0;overflow-wrap:anywhere}</style>
