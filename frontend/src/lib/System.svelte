<script>
  import { app } from './app.svelte.js';
  import { names, systemOf, systems } from './systems.js';
  let { host, size = 16 } = $props();
  const id = $derived(systemOf(host));
  const other = $derived(app.platforms.find((p) => p.id === id));
  const name = $derived(host.os?.name || other?.name || names[id] || 'Linux');
</script>

<svg class="system" width={size} height={size} viewBox="0 0 24 24" fill="currentColor" fill-rule="evenodd" role="img" aria-label={name}><title>{name}</title><path d={systems[id] ?? other?.icon ?? systems.linux} /></svg>

<style>.system{flex:none;color:var(--low)}</style>
