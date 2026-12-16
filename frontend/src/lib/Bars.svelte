<script>
  // One measure along time. Its own scale, and the same numbers in the table of the page.
  import { t } from './app.svelte.js';
  let { title, points, tone = 'ok' } = $props();    // points: label, short, value
  let at = $state(-1);
  const top = $derived.by(() => {
    const most = Math.max(1, ...points.map((p) => p.value)), size = 10 ** Math.floor(Math.log10(most));
    return [1, 2, 4, 5, 10].map((n) => n * size).find((n) => n >= most);
  });
  const half = $derived(top % 2 ? null : top / 2);
  // As many dates as fit below.
  const every = $derived(Math.ceil(points.length / 7));
  function keys(e) {
    const to = { ArrowRight: at + 1, ArrowLeft: at < 0 ? points.length - 1 : at - 1, Home: 0, End: points.length - 1, Escape: -1 }[e.key];
    if (to === undefined) return;
    e.preventDefault(); at = to < 0 ? -1 : Math.min(points.length - 1, to);
  }
</script>

<figure class="bars {tone}">
  <figcaption>{title}</figcaption>
  <!-- svelte-ignore a11y_no_noninteractive_tabindex, a11y_no_noninteractive_element_interactions -->
  <div class="plot" role="group" tabindex="0" aria-label={t('chart_of', title)} onkeydown={keys} onpointerleave={() => (at = -1)} onblur={() => (at = -1)}>
    <i class="rule"><em>{top}</em></i>{#if half}<i class="rule mid"><em>{half}</em></i>{/if}<i class="rule base"><em>0</em></i>
    {#each points as p, i (p.label)}
      <div class="slot" class:on={at === i} role="presentation" onpointerenter={() => (at = i)} onpointerdown={() => (at = i)}><span style:height="{(100 * p.value) / top}%"></span></div>
    {/each}
    {#if points[at]}<div class="tip" class:last={at > points.length * 0.7} style:left="{(100 * (at + 0.5)) / points.length}%"><b>{points[at].value}</b> {points[at].label}</div>{/if}
  </div>
  <div class="dates" aria-hidden="true">{#each points as p, i}<span>{i % every ? '' : p.short}</span>{/each}</div>
  <p class="hear" aria-live="polite">{points[at] ? `${points[at].label}: ${points[at].value}` : ''}</p>
</figure>

<style>
  .bars{margin:0;padding:14px 18px 8px}figcaption{color:var(--mid);padding-bottom:14px}
  .plot{position:relative;display:flex;height:120px;margin-inline-start:34px}
  .rule{position:absolute;inset:0 0 auto;border-top:1px solid var(--line)}.rule.mid{top:50%}.rule.base{top:auto;bottom:0;border-color:var(--low)}
  em{position:absolute;right:100%;top:-9px;padding-right:8px;font-style:normal;font-size:12px;color:var(--low)}
  .slot{position:relative;flex:1;display:flex;align-items:flex-end;justify-content:center}
  .slot span{width:calc(100% - 2px);max-width:24px;border-radius:4px 4px 0 0;background:var(--ok)}.bad .slot span{background:var(--bad)}
  .slot.on{background:var(--hover)}
  .dates{display:flex;margin-inline-start:34px;padding-top:5px;color:var(--low);font-size:12px}
  .dates span{flex:1;white-space:nowrap;display:flex;justify-content:center;overflow:visible}
  .tip{position:absolute;bottom:calc(100% - 14px);transform:translateX(-50%);padding:4px 9px;border:1px solid var(--line);border-radius:6px;background:var(--pop);color:var(--mid);white-space:nowrap;pointer-events:none;z-index:2}
  .tip.last{transform:translateX(-90%)}b{font-weight:600;color:var(--ink);margin-inline-end:4px}
  .hear{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}
</style>
