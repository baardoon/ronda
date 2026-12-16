<script>
  import { t } from './app.svelte.js';
  let { title, text, warning = '', action, danger = false, typed = '', ready = true, children, onconfirm, onclose } = $props();
  let error = $state(''), answer = $state(''), busy = $state(false);
  const open = (node) => node.showModal();
  async function confirm() {
    busy = true;
    try { await onconfirm(answer.trim()); onclose(); } catch (e) { error = e.text ?? String(e); busy = false; }
  }
</script>

<dialog {@attach open} {onclose} aria-label={title}>
  <div class="ask">
    <h2>{title}</h2>
    <p class="mid">{text}</p>
    {#if warning}<p>{warning}</p>{/if}
    {@render children?.()}
    {#if typed}<label><span>{t('type_name', typed)}</span><input bind:value={answer} autocomplete="off" spellcheck="false"></label>{/if}
    {#if error}<p class="error" role="alert">{error}</p>{/if}
    <div class="buttons">
      <button class="btn" onclick={onclose}>{t('cancel')}</button>
      <button class="btn" class:red={danger} class:main={!danger} disabled={busy || !ready || (typed && answer.trim() !== typed)} onclick={confirm}>{action}</button>
    </div>
  </div>
</dialog>
