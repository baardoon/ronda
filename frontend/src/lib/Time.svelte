<script>
  // The browser decides the format of its own time field, so this one is ours.
  import { hour12, t } from './app.svelte.js';
  let { value = $bindable() } = $props();
  const two = (n) => String(n).padStart(2, '0');
  const hour = $derived(+value.slice(0, 2)), minute = $derived(value.slice(3));
  const set = (h, m) => (value = `${two(h)}:${m}`);
  const half = $derived(hour < 12 ? 0 : 12);
</script>

<div class="time">
  <select aria-label={t('hour')} value={hour12() ? hour % 12 : hour} onchange={(e) => set(+e.target.value + (hour12() ? half : 0), minute)}>
    {#each Array(hour12() ? 12 : 24) as _, h}<option value={h}>{hour12() ? h || 12 : two(h)}</option>{/each}
  </select>
  <span>:</span>
  <select aria-label={t('minute')} value={minute} onchange={(e) => set(hour, e.target.value)}>
    {#each Array(60) as _, m}<option value={two(m)}>{two(m)}</option>{/each}
  </select>
  {#if hour12()}<select aria-label="AM/PM" value={half} onchange={(e) => set((hour % 12) + +e.target.value, minute)}><option value={0}>AM</option><option value={12}>PM</option></select>{/if}
</div>

<style>.time{display:flex;gap:6px;align-items:center}.time select{width:auto;min-width:72px}</style>
