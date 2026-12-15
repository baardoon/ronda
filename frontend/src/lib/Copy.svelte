<script>
  import { t } from './app.svelte.js';
  let { text } = $props();
  let done = $state(false);
  // Without HTTPS browsers do not offer the clipboard; a click on the text selects it.
  async function copy() {
    await navigator.clipboard.writeText(text);
    done = true;
    setTimeout(() => (done = false), 2000);
  }
</script>

<div>
  <code class="code">{text}</code>
  {#if navigator.clipboard}<button type="button" class="btn" onclick={copy}>{done ? t('copied') : t('copy')}</button>{/if}
</div>

<style>code{white-space:pre-wrap}div{display:grid;gap:8px;justify-items:start}code{width:100%}</style>
