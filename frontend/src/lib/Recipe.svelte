<script>
  // Makes a playbook by choosing steps. The server writes it: here it is only shown.
  import { api, t } from './app.svelte.js';
  import { create, examples, kinds, name, pack, unpack } from './recipes.js';
  let { id = 0, onsaved, onclose } = $props();
  let recipe = $state(null), open = $state(-1), error = $state(''), busy = $state(false), text = $state(''), file = $state(''), moved = $state('');
  let secrets = $state([]);      // {name, value, saved}
  async function act(action) {
    error = ''; busy = true;
    try { await action(); } catch (e) { error = e.text ?? String(e); if (e.data?.step) open = e.data.step - 1; }
    busy = false;
  }
  const start = (steps) => { recipe = { name: '', steps }; open = 0; };
  // svelte-ignore state_referenced_locally
  if (id) act(async () => {
    const saved = await api('GET', '/playbooks/' + id);
    recipe = { name: saved.name, steps: saved.steps.map(unpack) }; secrets = saved.secrets.map((n) => ({ name: n, value: '', saved: true }));
  });
  const add = (e) => { const kind = e.target.value; e.target.value = ''; if (!kind) return; recipe.steps.push(create(kind)); open = recipe.steps.length - 1; };
  const move = (i, by) => { const [step] = recipe.steps.splice(i, 1); recipe.steps.splice(i + by, 0, step); open = open === i ? i + by : open === i + by ? i : open; moved = t('step_moved', i + by + 1); };
  const copy = (i) => { recipe.steps.splice(i + 1, 0, $state.snapshot(recipe.steps[i])); open = i + 1; };
  const drop = (i) => { recipe.steps.splice(i, 1); open = -1; };
  const steps = () => $state.snapshot(recipe.steps).map(pack);
  const named = $derived(secrets.filter((s) => s.name));
  const show = () => act(async () => { ({ text, file } = await api('POST', '/playbooks/preview', { name: recipe.name || t('playbook_word'), steps: steps(), secrets: named.map((s) => s.name) })); });
  function download() {
    const link = Object.assign(document.createElement('a'), { href: URL.createObjectURL(new Blob([text], { type: 'application/yaml' })), download: file });
    link.click(); setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  }
  const save = (e) => { e.preventDefault(); act(async () => {
    const body = { name: recipe.name, steps: steps(), secrets: Object.fromEntries(named.map((s) => [s.name, s.value || null])) };
    const made = id ? (await api('PUT', '/playbooks/' + id, body), { id }) : await api('POST', '/playbooks', body);
    onsaved(made.id);
  }); };
  async function load(e, step) {
    const chosen = e.target.files[0]; if (!chosen) return;
    if (chosen.size > 200_000) { error = t('e_too_big'); return; }
    try { step.content = new TextDecoder('utf-8', { fatal: true }).decode(await chosen.arrayBuffer()); error = ''; } catch { error = t('only_text', chosen.name); }
    e.target.value = '';
  }
  // Each time a step or a secret changes, what was shown is no longer what it would do.
  $effect(() => { JSON.stringify([recipe?.steps, secrets.map((s) => s.name)]); text = ''; });
  const times = { '0 * * * *': 'cron_hour', '0 4 * * *': 'cron_day', '0 4 * * 0': 'cron_week', '0 4 1 * *': 'cron_month' };
</script>

{#snippet choice(step, field, options, label)}
  <label><span>{t(label)}</span><select bind:value={step[field]}>{#each options as [value, word]}<option {value}>{t(word)}</option>{/each}</select></label>
{/snippet}
{#snippet words(step, field, label, more = {}, hint = '')}
  <label><span>{t(label)}</span><input bind:value={step[field]} autocomplete="off" autocapitalize="none" spellcheck="false" maxlength="300" {...more}>{#if hint}<span class="hint">{t(hint)}</span>{/if}</label>
{/snippet}

<!-- A field that is wrong has to be seen. -->
<form class="pad" onsubmit={save} oninvalidcapture={(e) => { for (let d = e.target.closest('details'); d; d = d.parentElement.closest('details')) d.open = true; }}>
  {#if !recipe && !id}
    <p>{t('make_text')}</p>
    <div class="starts">
      <button type="button" onclick={() => { start([]); open = -1; }}><b>{t('ex_empty')}</b><span>{t('ex_empty_text')}</span></button>
      {#each Object.keys(examples) as x}<button type="button" onclick={() => start(examples[x]())}><b>{t('ex_' + x)}</b><span>{t('ex_' + x + '_text')}</span></button>{/each}
    </div>
    <div class="buttons"><button type="button" class="btn" onclick={onclose}>{t('cancel')}</button></div>
  {:else if recipe}
    <label class="narrow"><span>{t('name')}</span><input bind:value={recipe.name} required maxlength="64" autocomplete="off"></label>
    <ol>
      {#each recipe.steps as step, i (step)}
        <li>
          <div class="step">
            <button type="button" class="what" aria-expanded={open === i} onclick={() => (open = open === i ? -1 : i)}><i>{i + 1}</i><b>{step.title || name(step)}</b><span>{t('step_' + step.kind)}{step.only && ', ' + t('only_' + step.only)}</span></button>
            <button type="button" class="btn" disabled={i === 0} aria-label={t('step_up', i + 1)} title={t('step_up', i + 1)} onclick={() => move(i, -1)}>↑</button>
            <button type="button" class="btn" disabled={i === recipe.steps.length - 1} aria-label={t('step_down', i + 1)} title={t('step_down', i + 1)} onclick={() => move(i, 1)}>↓</button>
          </div>
          {#if open === i}
            <div class="fields">
              {#if step.kind === 'packages'}
                {@render choice(step, 'state', [['present', 'pk_present'], ['latest', 'pk_latest'], ['absent', 'pk_absent']], 'action')}
                {@render words(step, 'names', 'packages_names', { required: true, maxlength: 2000, placeholder: 'nginx curl' }, 'packages_names_hint')}
              {:else if step.kind === 'service'}
                {@render words(step, 'name', 'service_word', { required: true, placeholder: 'nginx' })}
                {@render choice(step, 'state', [['restarted', 'sv_restarted'], ['reloaded', 'sv_reloaded'], ['started', 'sv_started'], ['stopped', 'sv_stopped'], ['', 'as_it_is']], 'action')}
                {@render choice(step, 'enabled', [['', 'as_it_is'], ['yes', 'yes'], ['no', 'no']], 'at_boot')}
              {:else if step.kind === 'file'}
                {@render choice(step, 'action', [['write', 'fl_write'], ['line', 'fl_line'], ['folder', 'fl_folder'], ['delete', 'fl_delete']], 'action')}
                {@render words(step, 'path', 'whole_path', { required: true, placeholder: '/etc/example.conf', pattern: '/.*' })}
                {#if step.action === 'write'}
                  <label><span>{t('content')}</span><textarea bind:value={step.content} maxlength="200000" spellcheck="false"></textarea><span class="hint">{t('content_hint')}</span></label>
                  <label><span>{t('from_computer')}</span><input type="file" onchange={(e) => load(e, step)}></label>
                {:else if step.action === 'line'}
                  {@render words(step, 'line', 'the_line', { required: true, maxlength: 2000, placeholder: 'PermitRootLogin no' })}
                  {@render words(step, 'starts', 'line_starts', { placeholder: 'PermitRootLogin' }, 'line_starts_hint')}
                {:else if step.action === 'delete'}<p class="hint">{t('delete_path_hint')}</p>{/if}
                {#if step.action !== 'delete'}<div class="pair">{@render words(step, 'owner', 'owner', { placeholder: 'root' })}{@render words(step, 'mode', 'permissions', { placeholder: '0644', pattern: '[0-7]{3,4}' })}</div>{/if}
              {:else if step.kind === 'user'}
                {@render choice(step, 'state', [['present', 'us_present'], ['absent', 'us_absent']], 'action')}
                {@render words(step, 'name', 'user', { required: true, maxlength: 32 })}
                {#if step.state === 'present'}
                  <label><span>{t('public_keys')}</span><textarea bind:value={step.keys} spellcheck="false" placeholder="ssh-ed25519 AAAA…"></textarea><span class="hint">{t('public_keys_hint')}</span></label>
                  {@render words(step, 'shell', 'login_shell', { pattern: '/.*' }, 'login_shell_hint')}
                  <label class="check"><input type="checkbox" bind:checked={step.sudo}>{t('sudo_free')}</label>
                {:else}<label class="check"><input type="checkbox" bind:checked={step.remove_home}>{t('remove_home')}</label>{/if}
              {:else if step.kind === 'cron'}
                {@render choice(step, 'state', [['present', 'cr_present'], ['absent', 'cr_absent']], 'action')}
                {@render words(step, 'name', 'name', { required: true, maxlength: 80 }, 'cron_name_hint')}
                {#if step.state === 'present'}
                  <label><span>{t('how_often')}</span><select value={times[step.when] ? step.when : ''} onchange={(e) => (step.when = e.target.value)}>{#each Object.entries(times) as [value, word]}<option {value}>{t(word)}</option>{/each}<option value="">{t('cron_other')}</option></select></label>
                  {#if !times[step.when]}{@render words(step, 'when', 'cron_when', { required: true, placeholder: '30 2 * * 1-5' }, 'cron_when_hint')}{/if}
                  {@render words(step, 'command', 'step_command', { required: true, maxlength: 1000 })}
                {/if}
                {@render words(step, 'user', 'as_user', { required: true, maxlength: 32 })}
              {:else if step.kind === 'reboot'}
                <label class="check"><input type="checkbox" bind:checked={step.always}>{t('rb_always')}</label><p class="hint">{t('reboot_step_hint')}</p>
              {:else if step.kind === 'check'}
                {@render choice(step, 'what', [['service', 'ck_service'], ['port', 'ck_port'], ['url', 'ck_url']], 'what_to_check')}
                {#if step.what === 'service'}{@render words(step, 'service', 'service_word', { required: true, placeholder: 'nginx' })}
                {:else if step.what === 'port'}<label><span>{t('port')}</span><input type="number" min="1" max="65535" required bind:value={step.port}></label>
                {:else}<div class="pair">{@render words(step, 'url', 'web_address', { required: true, placeholder: 'http://127.0.0.1/', pattern: 'https?://.*' })}<label><span>{t('answer_code')}</span><input type="number" min="100" max="599" required bind:value={step.status}></label></div>{/if}
                <p class="hint">{t('check_step_hint')}</p>
              {:else}
                <label><span>{t('step_command')}</span><textarea bind:value={step.command} required maxlength="20000" spellcheck="false"></textarea><span class="hint">{t('command_step_hint')}</span></label>
                <label class="check"><input type="checkbox" bind:checked={step.only_reads}>{t('only_reads')}</label>
                <details><summary>{t('command_more')}</summary><div>
                  {@render words(step, 'codes', 'good_codes', { pattern: '[0-9]+([ ,]+[0-9]+)*', placeholder: '0' }, 'good_codes_hint')}
                  {@render words(step, 'bad_text', 'bad_text', { maxlength: 200 })}
                  <div class="pair">{@render words(step, 'folder', 'in_folder', { placeholder: '/srv/app', pattern: '/.*' })}{@render words(step, 'user', 'as_user', { placeholder: 'root', maxlength: 32 })}</div>
                </div></details>
              {/if}
              <details open={!!step.only || step.after_change || step.go_on}><summary>{t('when_step')}</summary><div>
                {@render words(step, 'title', 'step_title', { maxlength: 80, placeholder: name(step) })}
                {@render choice(step, 'only', [['', 'only_any'], ['Debian', 'only_Debian'], ['RedHat', 'only_RedHat']], 'on_which')}
                {#if i}<label class="check"><input type="checkbox" bind:checked={step.after_change}>{t('after_change')}</label>{/if}
                <label class="check"><input type="checkbox" bind:checked={step.go_on}>{t('even_fails')}</label>
              </div></details>
              <div class="buttons"><button type="button" class="btn" onclick={() => copy(i)}>{t('duplicate')}</button><button type="button" class="btn red" onclick={() => drop(i)}>{t('remove_step')}</button></div>
            </div>
          {/if}
        </li>
      {/each}
    </ol>
    <label class="narrow"><span>{t('add_step')}</span><select onchange={add} value=""><option value="">{t('choose_step')}</option>{#each kinds as k}<option value={k}>{t('step_' + k)}</option>{/each}</select></label>
    <p class="aside" aria-live="polite">{moved}</p>
    <section class="secrets">
      <h2>{t('secrets')}</h2><p class="hint">{t('secrets_hint')}</p>
      {#each secrets as s, i}
        <div class="secret">
          <input aria-label={t('secret_name')} placeholder="TOKEN" bind:value={s.name} disabled={s.saved} required maxlength="40" pattern="[A-Z][A-Z0-9_]*" title={t('secret_name_hint')} autocomplete="off" spellcheck="false" oninput={() => (s.name = s.name.toUpperCase())}>
          <input aria-label={t('secret_value')} type="password" bind:value={s.value} required={!s.saved} minlength="4" maxlength="1000" placeholder={s.saved ? t('saved_blank') : t('secret_value')} autocomplete="new-password">
          <button type="button" class="btn" onclick={() => secrets.splice(i, 1)}>{t('delete')}</button>
        </div>
      {/each}
      <div class="buttons"><button type="button" class="btn" onclick={() => secrets.push({ name: '', value: '', saved: false })}>{t('add_secret')}</button></div>
    </section>
    {#if text}<pre>{text}</pre><div class="buttons"><button type="button" class="btn" onclick={download}>{t('download_it', file)}</button></div>{/if}
    {#if error}<p class="error" role="alert">{error}</p>{/if}
    <p class="hint">{t('made_then_review')}</p>
    <div class="buttons"><button class="btn main" disabled={busy || !recipe.steps.length}>{t(busy ? 'loading' : 'save_and_review')}</button><button type="button" class="btn" disabled={busy || !recipe.steps.length} onclick={show}>{t('see_playbook')}</button><button type="button" class="btn" onclick={onclose}>{t('cancel')}</button></div>
  {:else if error}<p class="error" role="alert">{error}</p>{/if}
</form>

<style>
  form{padding:16px 18px;border-bottom:1px solid var(--line);display:grid;gap:16px}form>*{max-width:760px}.narrow{max-width:420px}
  .starts{border-top:1px solid var(--line)}.starts button{display:grid;gap:2px;width:100%;padding:9px 8px;border-bottom:1px solid var(--line)}.starts button:hover{background:var(--hover)}
  .starts b{font-weight:500}.starts span{color:var(--low)}
  ol{list-style:none;margin:0;padding:0;border-top:1px solid var(--line)}ol:empty{display:none}li{border-bottom:1px solid var(--line)}
  .step{display:flex;gap:6px;align-items:center;min-height:40px}.what{flex:1;display:flex;gap:10px;align-items:baseline;padding:9px 8px;overflow:hidden}
  .what:hover{background:var(--hover)}.what i{font-style:normal;color:var(--low);min-width:16px}.what b{font-weight:500;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.what span{color:var(--low);white-space:nowrap}
  .fields{display:grid;gap:14px;padding:6px 8px 18px 34px;max-width:640px}.fields textarea{height:130px}
  .pair{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px;align-items:start}
  .secrets{display:grid;gap:10px;border-top:1px solid var(--line);padding-top:16px}.secret{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.4fr) auto;gap:8px;align-items:center}
  pre{max-height:50vh;overflow:auto;border:1px solid var(--line);border-radius:6px;padding:10px 12px}
  .aside{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}
  @media(max-width:700px){.fields{padding-inline-start:8px}.what{flex-wrap:wrap;gap:2px 10px}.what b{white-space:normal;flex:1}.what span{flex-basis:100%;padding-inline-start:26px}}
</style>
