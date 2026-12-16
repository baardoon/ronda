<script>
  // The account of the company: OpenID Connect.
  import { api, t } from './app.svelte.js';
  import Copy from './Copy.svelte';
  import Roles from './Roles.svelte';
  let data = $state(null), secret = $state(''), error = $state(''), done = $state(false), busy = $state(false), open = $state(false);
  const load = async () => { data = await api('GET', '/sso'); open = data.enabled; };
  load().catch((e) => (error = e.text));
  async function save(e) {
    e?.preventDefault(); busy = true; error = ''; done = false;
    const { has_secret, back, ...body } = $state.snapshot(data);
    try { await api('PUT', '/sso', { ...body, secret: secret || null }); secret = ''; await load(); done = true; } catch (x) { error = x.text; }
    busy = false;
  }
  const move = (i) => data.rules.splice(i - 1, 2, data.rules[i], data.rules[i - 1]);
</script>

<h2>{t('company')}</h2>
<p class="mid">{t('company_hint')}</p>
{#if data && !open}<div class="buttons"><button class="btn" onclick={() => { open = data.enabled = true; if (!data.rules.length) data.rules.push({ who: '', role: 'viewer', tags: [] }); }}>{t('set_up')}</button></div>
{:else if data}
  <form class="form" onsubmit={save}>
    <div><p class="hint">{t('company_back')}</p><Copy text={data.back} /></div>
    <label><span>{t('issuer')}</span><input bind:value={data.issuer} required={data.enabled} type="url" placeholder="https://login.example.com" spellcheck="false"><span class="hint">{t('issuer_hint')}</span></label>
    <label><span>{t('client_id')}</span><input bind:value={data.client_id} required={data.enabled} autocomplete="off" spellcheck="false"></label>
    <label><span>{t('client_secret')}</span><input type="password" bind:value={secret} required={data.enabled && !data.has_secret} autocomplete="new-password" placeholder={data.has_secret ? t('saved_secret') : ''}></label>
    <label><span>{t('button_text')}</span><input bind:value={data.label} maxlength="40" placeholder="Entra ID"></label>
    <div class="rules"><p>{t('rules')}</p><p class="hint">{t('rules_hint')}</p>
      {#each data.rules as rule, i}
        <div class="rule"><label><span>{i + 1}. {t('rule_who')}</span><input bind:value={rule.who} required maxlength="200" autocomplete="off" spellcheck="false"></label>
          <Roles bind:role={rule.role} bind:tags={rule.tags} />
          <div class="buttons">{#if i}<button type="button" class="btn" onclick={() => move(i)}>{t('move_up')}</button>{/if}<button type="button" class="btn" onclick={() => data.rules.splice(i, 1)}>{t('remove')}</button></div></div>
      {/each}
      <div class="buttons"><button type="button" class="btn" onclick={() => data.rules.push({ who: '', role: 'viewer', tags: [] })}>{t('add_rule')}</button></div></div>
    <details><summary>{t('more_options')}</summary><div>
      <label><span>{t('claim')}</span><input bind:value={data.claim} required maxlength="200" spellcheck="false"><span class="hint">{t('claim_hint')}</span></label>
      <label><span>{t('scopes')}</span><input bind:value={data.scopes} spellcheck="false" placeholder="groups"></label></div></details>
    <label class="check"><input type="checkbox" bind:checked={data.enabled}>{t('company_on')}</label>
    <div class="buttons"><button class="btn main" disabled={busy}>{busy ? t('testing') : t('save')}</button>{#if done}<span class="good" role="status">{t('saved')}</span>{/if}</div>
  </form>
{/if}
{#if error}<p class="error" role="alert">{error}</p>{/if}

<style>.form{max-width:none}.rules{display:grid;gap:10px}.rule{display:grid;gap:10px;border-inline-start:2px solid var(--line);padding-inline-start:14px}</style>
