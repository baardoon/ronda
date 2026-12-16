<script>
  // Days of the week, from Monday, which is 0.
  import { app, t } from './app.svelte.js';
  let { value = $bindable() } = $props();
  const day = (d, weekday) => new Date(Date.UTC(2024, 0, 1 + d)).toLocaleDateString(app.language, { weekday, timeZone: 'UTC' });
</script>

<fieldset><legend>{t('days')}</legend>{#each [0, 1, 2, 3, 4, 5, 6] as d}<label class="check" title={day(d, 'long')}><input type="checkbox" value={d} bind:group={value}>{day(d, 'short')}</label>{/each}</fieldset>

<style>fieldset{border:0;margin:0;padding:0;display:flex;flex-wrap:wrap;gap:6px 14px}legend{padding:0 0 6px;color:var(--mid)}</style>
