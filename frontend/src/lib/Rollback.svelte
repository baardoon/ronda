<script>
  import { api, go, refresh, t } from './app.svelte.js';
  import Dialog from './Dialog.svelte';
  let { host, snapshot, onclose } = $props();
  const taken = $derived(new Date(snapshot.created * 1000).toLocaleString());
</script>

<Dialog title={t('confirm_rollback', host.name)} text={t('rollback_text', taken)} warning={t('data_lost')} typed={host.name} action={t('go_back')} danger {onclose}
  onconfirm={async (name) => { const { id } = await api('POST', `/snapshots/${snapshot.id}/rollback`, { name }); refresh().catch(() => {}); go('/runs/' + id); }} />
