<script lang="ts">
  import { onMount } from "svelte";
  import { ago, errText, pendingNotes, syncNow, type PendingNote, type PhoneState, type SyncResult } from "./phone";
  import { t } from "$shared/i18n.svelte";
  import ReachHelp from "./ReachHelp.svelte";

  let { state: st, onstate }: { state: PhoneState; onstate: (s: PhoneState) => void } = $props();
  let busy = $state(false);
  let last: SyncResult | null = $state(null);
  let waiting: PendingNote[] = $state([]);
  // how long the oldest note has waited for the PC
  const oldest = $derived(waiting.map((n) => n.recorded_utc).filter(Boolean).sort()[0] ?? null);
  const loadWaiting = () => pendingNotes().then((n) => (waiting = n)).catch(() => (waiting = []));
  onMount(loadWaiting);

  async function run() {
    busy = true;
    try {
      const r = await syncNow();
      last = r.result;
      onstate(r.state);
      loadWaiting();
    } catch (e) {
      last = { error: String(e) };
    } finally {
      busy = false;
    }
  }
</script>

<section class="screen" data-screen="sync" aria-label={t("phone.tab.sync")}>
  <h1>{t("phone.tab.sync")}</h1>
  <dl class="kv card">
    <dt>{t("phone.sync.pc")}</dt><dd>{st.pc_name}</dd>
    <dt>{t("phone.sync.address")}</dt><dd>{st.pc_address}</dd>
    <dt>{t("phone.sync.last")}</dt><dd data-testid="last-sync">{ago(st.last_sync_utc)}</dd>
    <dt>{t("phone.sync.waiting")}</dt><dd data-testid="queued">{t("phone.sync.sessions", { count: st.queued_usage })} · {t("phone.sync.notes", { count: st.queued_notes })}</dd>
    <dt>{t("phone.sync.phone_time")}</dt><dd>{st.paused ? t("phone.sync.paused") : st.usage_access ? t("phone.sync.counted") : t("phone.sync.no_access")}</dd>
  </dl>
  {#if st.queued_notes > 0 && oldest}
    <div class="card tint row waiting" data-testid="waiting-notes">
      <span class="hint">{t("phone.sync.oldest", { ago: ago(oldest) })}</span>
      <button type="button" class="btn small primary" data-action="send-now" disabled={busy} onclick={run}>{t("phone.sync.send_now")}</button>
    </div>
  {/if}
  {#if st.last_error}<p class="card err" role="alert">{errText(st.last_error)}</p>{/if}
  <ReachHelp message={last?.error ?? st.last_error ?? ""} onretry={busy ? undefined : run} />
  <button type="button" class="btn primary block" data-action="sync-now" disabled={busy} onclick={run}>{busy ? t("phone.syncing") : t("phone.sync.now")}</button>
  {#if last && !last.error}
    <p class="ok" role="status">{t("phone.sync.sent", { sessions: last.sent_sessions ?? 0, notes: last.sent_notes ?? 0, episodes: last.episodes ?? 0 })}</p>
  {:else if last?.error}
    <p class="err" role="alert">{errText(last.error)}</p>
  {/if}
  <p class="hint">{t("phone.sync.hint")}</p>
</section>

<style>
  .waiting { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; }
</style>
