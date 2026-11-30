<script lang="ts">
  import { ago, syncNow, type PhoneState, type SyncResult } from "./phone";
  import ReachHelp from "./ReachHelp.svelte";

  let { state: st, onstate }: { state: PhoneState; onstate: (s: PhoneState) => void } = $props();
  let busy = $state(false);
  let last: SyncResult | null = $state(null);

  async function run() {
    busy = true;
    try {
      const r = await syncNow();
      last = r.result;
      onstate(r.state);
    } catch (e) {
      last = { error: String(e) };
    } finally {
      busy = false;
    }
  }
</script>

<section class="screen" data-screen="sync" aria-label="Sync">
  <h1>Sync</h1>
  <dl class="kv card">
    <dt>PC</dt><dd>{st.pc_name}</dd>
    <dt>Address</dt><dd>{st.pc_address}</dd>
    <dt>Last sync</dt><dd data-testid="last-sync">{ago(st.last_sync_utc)}</dd>
    <dt>Waiting</dt><dd data-testid="queued">{st.queued_usage} app sessions · {st.queued_notes} notes</dd>
    <dt>Phone time</dt><dd>{st.paused ? "paused" : st.usage_access ? "counted" : "off (no Usage Access)"}</dd>
  </dl>
  {#if st.last_error}<p class="card err" role="alert">{st.last_error}</p>{/if}
  <ReachHelp message={last?.error ?? st.last_error ?? ""} onretry={busy ? undefined : run} />
  <button type="button" class="btn primary block" disabled={busy} onclick={run}>{busy ? "Syncing…" : "Sync now"}</button>
  {#if last && !last.error}
    <p class="ok" role="status">Sent {last.sent_sessions ?? 0} app sessions and {last.sent_notes ?? 0} notes; {last.episodes ?? 0} episodes updated.</p>
  {/if}
  <p class="hint">The phone syncs by itself about every 30 minutes when it is on Wi-Fi and the battery is not low. Nothing is lost while the PC is off: it waits here.</p>
</section>
