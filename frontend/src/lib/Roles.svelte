<script>
  // What somebody can do, and on which hosts.
  import { app, t } from './app.svelte.js';
  let { role = $bindable(), tags = $bindable(), admin = true } = $props();
  const known = $derived([...new Set([...(app.hosts ?? []).flatMap((h) => h.tags), ...tags])].sort());
  const seen = $derived((app.hosts ?? []).filter((h) => h.tags.some((x) => tags.includes(x))).length);
</script>

<label><span>{t('role')}</span><select bind:value={role}>{#each admin ? ['viewer', 'operator', 'admin'] : ['viewer', 'operator'] as x}<option value={x}>{t('role_' + x)}</option>{/each}</select><span class="hint">{t('role_hint_' + role)}</span></label>
{#if role !== 'admin'}
  <fieldset><legend>{t('only_tags')}</legend>
    {#each known as x}<label class="check"><input type="checkbox" value={x} bind:group={tags}>{x}</label>{:else}<span class="hint">{t('no_tags_yet')}</span>{/each}
    <p class="hint">{tags.length ? t('tags_see', seen) : t('tags_all')}</p></fieldset>
{/if}

<style>fieldset{border:0;margin:0;padding:0;display:flex;flex-wrap:wrap;gap:6px 14px}legend{padding:0 0 6px;color:var(--mid)}.hint{flex-basis:100%}</style>
