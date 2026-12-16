<script>
  // Hosts by how they are: the icon, what it means, how many and which ones.
  import Icon from './Icon.svelte';
  let { groups, href } = $props();
</script>

{#each groups.filter((g) => g.hosts.length) as g (g.label)}
  <div class="line">
    <span class="state {g.status}"><Icon status={g.status} /></span><span>{g.label}</span><b>{g.hosts.length}</b>
    <p class="mid">{#each g.hosts as h, i}{i ? ', ' : ''}{#if href(h)}<a href={href(h)}>{h.name}</a>{:else}{h.name}{/if}{/each}</p>
  </div>
{/each}

<style>
  .line{display:grid;grid-template-columns:14px minmax(0,1fr) auto;gap:1px 9px;align-items:center;padding:8px 18px;border-bottom:1px solid var(--line)}
  b{font-weight:500}p{grid-column:2/-1;font-weight:400;overflow-wrap:anywhere}a:hover{text-decoration:underline}
</style>
