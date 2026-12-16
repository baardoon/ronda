<script>
  // The shape alone tells the state; colour comes from the parent and only reinforces it.
  let { status } = $props();
</script>

<svg width="14" height="14" viewBox="0 0 14 14" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true">
  {#if status === 'running'}
    <circle cx="7" cy="7" r="6" /><path d="M7 3.5V7l2.4 1.6" />
  {:else if status === 'ok'}
    <path d="M3 7.3 5.8 10 11 4.4" />
  {:else if status === 'changed'}
    <circle cx="7" cy="7" r="7" fill="currentColor" stroke="none" /><path d="M4 7.2 6.2 9.3 10 5" stroke="var(--bg)" stroke-width="1.6" />
  {:else if status === 'failed' || status === 'halted'}
    <circle cx="7" cy="7" r="7" fill="currentColor" stroke="none" /><path d="m4.8 4.8 4.4 4.4m0-4.4L4.8 9.2" stroke="var(--bg)" stroke-width="1.6" />
  {:else if status === 'interrupted'}
    <path d="M7 1.5 13 12.5H1z" /><path d="M7 5.5v3.2m0 1.2v1" />
  {:else if status === 'skipped' || status === 'not_started' || status === 'stopped'}
    <path d="M4 7h6" />
  {:else if status === 'offline'}
    <path d="M7 1.5v5M4 3.3a5 5 0 1 0 6 0" />
  {:else if status === 'reverted'}
    <path d="M5.5 3 3 5.5 5.5 8M3.4 5.5H8a3 3 0 0 1 0 6H6" />
  {:else}
    <circle cx="7" cy="7" r="6" stroke-dasharray="1.6 2.2" />
  {/if}
</svg>
