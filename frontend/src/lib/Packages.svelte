<script>
  import { t } from './app.svelte.js';
  let { packages } = $props();
</script>

{#each packages as p (p.name)}
  <div class="pk">{p.name}<i>{p.security ? t('security') : ''}</i><span>{p.current || '—'} → {p.candidate}</span></div>
{/each}
