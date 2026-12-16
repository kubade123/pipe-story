<script lang="ts">
  import { onMount } from "svelte";
  import { ago, errText, pendingNotes, relayConnect, relayDisconnect, requestNotifications, syncNow, getState, type PendingNote, type PhoneState, type SyncResult } from "./phone";
  import { t } from "$shared/i18n.svelte";
  import ReachHelp from "./ReachHelp.svelte";

  let { state: st, onstate }: { state: PhoneState; onstate: (s: PhoneState) => void } = $props();
  let busy = $state(false);
  let connecting = $state(false);
  let relayErr: string | null = $state(null);
  let last: SyncResult | null = $state(null);
  let waiting: PendingNote[] = $state([]);
  // how long the oldest note has waited for the PC
  const oldest = $derived(waiting.map((n) => n.recorded_utc).filter(Boolean).sort()[0] ?? null);
  // the encrypted Google Drive relay (docs/RELAY.md): shown once the PC turned it on and gave this phone the key
  const relay = $derived(st.relay?.enabled ? st.relay : null);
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

  async function connect() {
    connecting = true;
    relayErr = null;
    try {
      onstate(await relayConnect());
    } catch (e) {
      relayErr = String(e);
    } finally {
      connecting = false;
    }
  }

  async function disconnect() {
    onstate(await relayDisconnect());
  }

  async function notifyOn() {
    await requestNotifications().catch(() => null);
    onstate(await getState());
  }
</script>

<section class="screen" data-screen="sync" aria-label={t("phone.tab.sync")}>
  <h1>{t("phone.tab.sync")}</h1>
  <dl class="kv card">
    <dt>{t("phone.sync.pc")}</dt><dd>{st.pc_name}</dd>
    <dt>{t("phone.sync.address")}</dt><dd>{st.pc_address}</dd>
    {#if relay?.route}
      <dt>{t("phone.sync.route")}</dt><dd data-testid="route">{relay.route === "relay" ? t("phone.sync.route_relay") : t("phone.sync.route_lan")}</dd>
    {/if}
    <dt>{t("phone.sync.last")}</dt><dd data-testid="last-sync">{ago(st.last_sync_utc)}</dd>
    <dt>{t("phone.sync.waiting")}</dt><dd data-testid="queued">{t("phone.sync.sessions", { count: st.queued_usage })} · {t("phone.sync.notes", { count: st.queued_notes })}{#if relay?.queued_edits}{" · "}{t("phone.sync.changes", { count: relay.queued_edits })}{/if}</dd>
    <dt>{t("phone.sync.phone_time")}</dt><dd>{st.paused ? t("phone.sync.paused") : st.usage_access ? t("phone.sync.counted") : t("phone.sync.no_access")}</dd>
  </dl>
  {#if st.queued_notes > 0 && oldest}
    <div class="card tint row waiting" data-testid="waiting-notes">
      <span class="hint">{t("phone.sync.oldest", { ago: ago(oldest) })}</span>
      <button type="button" class="btn small primary" data-action="send-now" disabled={busy} onclick={run}>{t("phone.sync.send_now")}</button>
    </div>
  {/if}
  {#if relay}
    <div class="card relay" data-testid="relay">
      <h2>{t("phone.sync.relay.title")}</h2>
      {#if relay.backend !== "gdrive"}
        <p class="hint">{t("phone.sync.relay.folder")}</p>
      {:else if !relay.signed_in}
        <p class="hint">{t("phone.sync.relay.connect_hint")}</p>
        {#if relay.account}<p class="hint">{t("phone.sync.relay.account", { account: relay.account })}</p>{/if}
        <button type="button" class="btn primary block" data-action="relay-connect" disabled={connecting} onclick={connect}>{connecting ? t("phone.sync.relay.connecting") : t("phone.sync.relay.connect")}</button>
      {:else}
        <p class="ok">{t("phone.sync.relay.connected")}{#if relay.last_utc}{" · "}{ago(relay.last_utc)}{/if}</p>
        {#if relay.account}<p class="hint">{t("phone.sync.relay.account", { account: relay.account })}</p>{/if}
        {#if !relay.published}<p class="hint">{t("phone.sync.relay.not_published")}</p>{/if}
      {/if}
      {#if relay.error}<p class="err" role="alert" data-testid="relay-error">{errText(relay.error)}</p>{/if}
      {#if relayErr}<p class="err" role="alert">{errText(relayErr)}</p>{/if}
      {#if relay.bad > 0}<p class="hint">{t("phone.sync.relay.bad", { count: relay.bad })}</p>{/if}
      {#if relay.signed_in && !st.notifications}
        <div class="row notify">
          <span class="hint">{t("phone.sync.relay.notify_hint")}</span>
          <button type="button" class="btn small" data-action="relay-notify" onclick={notifyOn}>{t("phone.sync.relay.notify_on")}</button>
        </div>
      {/if}
      {#if relay.signed_in}
        <button type="button" class="btn small link" data-action="relay-disconnect" onclick={disconnect}>{t("phone.sync.relay.disconnect")}</button>
      {/if}
    </div>
  {/if}
  {#if st.last_error && st.last_error !== relay?.error}<p class="card err" role="alert">{errText(st.last_error)}</p>{/if}
  <ReachHelp message={relay?.signed_in ? "" : (last?.error ?? st.last_error ?? "")} onretry={busy ? undefined : run} />
  <button type="button" class="btn primary block" data-action="sync-now" disabled={busy} onclick={run}>{busy ? t("phone.syncing") : t("phone.sync.now")}</button>
  {#if last && !last.error}
    <p class="ok" role="status">{t("phone.sync.sent", { sessions: last.sent_sessions ?? 0, notes: last.sent_notes ?? 0, episodes: last.episodes ?? 0 })}</p>
  {:else if last?.error && last.error !== relay?.error}
    <p class="err" role="alert">{errText(last.error)}</p>
  {/if}
  <p class="hint">{relay?.signed_in ? t("phone.sync.hint_relay") : t("phone.sync.hint")}</p>
</section>

<style>
  .waiting { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; }
  .relay { display: flex; flex-direction: column; gap: 8px; }
  .relay h2 { margin: 0; font-size: 1rem; }
  .relay p { margin: 0; }
  .notify { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
  .relay .link { align-self: flex-start; }
</style>
