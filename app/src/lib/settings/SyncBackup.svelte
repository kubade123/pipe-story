<script lang="ts">
  // Settings → Sync & backup (docs/RELAY.md): connect Google, turn the encrypted relay on,
  // see when it last synced and backed up. The work happens on the app's own thread.
  import { onDestroy, onMount } from "svelte";
  import { googleConnect, googleDisconnect, googleSetClient, relayBackupNow, relayPhrasePrompted, relaySet, relayStatus, relaySyncNow, relayTakeOver, restoreRestart, restoreResume, restoreRollback } from "../relay";
  import RecoveryPhrase from "./RecoveryPhrase.svelte";
  import Restore from "./Restore.svelte";
  import type { RelayStatus } from "../relay";
  import { fmtDateTime, t, tmsg } from "../i18n.svelte";

  let st = $state<RelayStatus | null>(null);
  let busy = $state(""); // "connect" | "toggle" | …
  let note = $state("");
  let clientId = $state("");
  let clientSecret = $state("");
  let timer: ReturnType<typeof setInterval> | undefined;
  let phraseOpen = $state(false);
  let restoreOpen = $state(false);

  async function refresh() {
    try {
      st = await relayStatus();
    } catch (e) {
      note = tmsg(e);
    }
  }

  // the relay was on before the recovery phrase existed: ask once (RELAY.md §2.3)
  async function promptOnce() {
    if (st?.enabled && !st.phrase_made_ms && !st.phrase_prompted && !phraseOpen) {
      phraseOpen = true;
      st = await relayPhrasePrompted().catch(() => st);
    }
  }

  async function toggle(on: boolean) {
    await run("toggle", () => relaySet({ enabled: on }));
    // just turned on and no phrase yet: show it now
    if (on && st?.enabled && !st.phrase_made_ms) phraseOpen = true;
  }

  async function run(what: string, f: () => Promise<RelayStatus>) {
    busy = what;
    note = "";
    try {
      st = await f();
    } catch (e) {
      note = tmsg(e);
      await refresh();
    } finally {
      busy = "";
    }
  }

  // a restore stopped half way: finish or undo it, then start again on that data (§7.1)
  async function settle(f: () => Promise<unknown>) {
    busy = "settle";
    note = "";
    try {
      await f();
      await restoreRestart();
    } catch (e) {
      note = tmsg(e);
      await refresh();
    } finally {
      busy = "";
    }
  }

  const when = (ms: number | null | undefined) => (ms ? fmtDateTime(new Date(ms).toISOString()) : t("ui.common.never"));
  const size = (n: number) => (n >= 1e9 ? `${(n / 1e9).toFixed(1)} GB` : n >= 1e6 ? `${Math.round(n / 1e6)} MB` : `${Math.max(0, Math.round(n / 1e3))} KB`);
  const errText = (kind: string | undefined) => t(`ui.relay.err.${["offline", "auth", "full"].includes(kind ?? "") ? kind : "other"}`);
  const connected = $derived(!!st?.google.account);
  const ready = $derived(!!st && (st.backend === "folder" ? !!st.folder : connected));

  onMount(() => {
    refresh().then(promptOnce);
    timer = setInterval(() => { if (st?.enabled || restoreOpen) refresh(); }, 10_000);
  });
  onDestroy(() => clearInterval(timer));
</script>

<fieldset class="group" aria-label={t("ui.relay.legend")} data-testid="sync-backup">
  <legend>{t("ui.relay.legend")}</legend>
  <p class="hint">{t("ui.relay.hint")}</p>

  {#if st}
    {#if st.restore_unfinished}
      <div class="notice err" role="alert" data-testid="restore-unfinished">
        <p>{t("ui.restore.unfinished")}</p>
        <p class="buttons">
          <button type="button" class="btn primary" data-action="restore-finish" disabled={!!busy} onclick={() => settle(restoreResume)}>{t("ui.restore.finish")}</button>
          <button type="button" class="btn" data-action="restore-rollback" disabled={!!busy} onclick={() => { if (confirm(t("ui.restore.rollback_confirm"))) settle(restoreRollback); }}>{t("ui.restore.rollback")}</button>
        </p>
      </div>
    {/if}
    {#if st.enabled && st.not_main_ms}
      <div class="notice" role="status" data-testid="not-main">
        <p>{t("ui.relay.not_main", { when: when(st.not_main_ms) })}</p>
        {#if st.rotate_pending}<p>{t("ui.relay.rotate_waiting")}</p>{/if}
        <p class="buttons">
          <button type="button" class="btn" data-action="relay-take-over" disabled={!!busy} onclick={() => { if (confirm(t("ui.relay.take_over_confirm"))) run("take_over", relayTakeOver); }}>{t("ui.relay.take_over")}</button>
        </p>
      </div>
    {/if}
    {#each (st.closing ?? []).filter((c) => c.waiting > 0) as c (c.key_id)}
      <p class="notice" role="status" data-testid="key-closing">{t("ui.relay.closing_waiting", { count: c.waiting, when: when(c.since_ms) })}</p>
    {/each}
    {#if st.close_warning}
      <p class="notice err" role="alert" data-testid="close-warning">{t("ui.relay.close_warning", { count: st.close_warning.dropped, devices: st.close_warning.devices.join(", "), when: when(st.close_warning.at_ms) })}</p>
    {/if}
    {#if st.junk_claim_ms}<p class="hint" data-testid="junk-claim">{t("ui.relay.junk_claim", { when: when(st.junk_claim_ms) })}</p>{/if}
    {#if st.keyring_problem}<p class="notice err" role="alert">{t("ui.relay.keyring_problem")}</p>{/if}
    {#if !st.google.configured && st.backend === "gdrive"}
      <p class="notice" role="status">{t("ui.relay.not_set_up")}</p>
    {:else if connected}
      <p class="account">
        <span>{t("ui.relay.connected_as", { email: st.google.account?.email ?? "Google" })}</span>
        <button type="button" class="btn" disabled={!!busy} onclick={() => { if (confirm(t("ui.relay.disconnect_confirm"))) run("disconnect", googleDisconnect); }}>{t("ui.relay.disconnect")}</button>
      </p>
    {:else if st.backend === "gdrive"}
      <button type="button" class="btn primary" data-action="google-connect" disabled={!!busy} onclick={() => run("connect", googleConnect)}>
        {busy === "connect" ? t("ui.relay.connecting") : t("ui.relay.connect")}
      </button>
      {#if busy === "connect"}<p class="hint">{t("ui.relay.connect_hint")}</p>{/if}
    {/if}

    <label class="check">
      <input type="checkbox" checked={st.enabled} disabled={!!busy || (!st.enabled && !ready)} onchange={(e) => toggle(e.currentTarget.checked)} />
      {t("ui.relay.enable")}
    </label>

    {#if st.enabled}
      <dl class="facts">
        <dt>{t("ui.relay.last_sync")}</dt><dd>{st.busy ? t("ui.relay.syncing") : when(st.last_sync_ms)}</dd>
        <dt>{t("ui.relay.last_backup")}</dt>
        <dd>{when(st.last_backup_ms)}{#if st.last_backup}{" · "}{t("ui.relay.backup_line", { files: st.last_backup.files, size: size(st.last_backup.bytes) })}{/if}</dd>
      </dl>
      {#if st.last_error}<p class="notice err" role="alert">{errText(st.last_error.kind)}</p>{/if}
      {#if st.counts?.bad_blobs}<p class="hint">{t("ui.relay.bad_blobs", { count: st.counts.bad_blobs })}</p>{/if}
      {#if phraseOpen}
        <RecoveryPhrase ondone={(s) => { phraseOpen = false; if (s) st = s; }} />
      {:else if st.phrase_made_ms}
        <p class="account">
          <span>{t("ui.recovery.made", { when: when(st.phrase_made_ms) })}</span>
          <button type="button" class="btn" data-action="phrase-new" disabled={!!busy} onclick={() => { if (confirm(t("ui.recovery.new_confirm"))) phraseOpen = true; }}>{t("ui.recovery.new")}</button>
        </p>
      {:else}
        <p class="notice" role="status">
          {t("ui.recovery.missing")}
          <button type="button" class="btn primary" data-action="phrase-make" onclick={() => (phraseOpen = true)}>{t("ui.recovery.make")}</button>
        </p>
      {/if}
      <p class="buttons">
        <button type="button" class="btn" data-action="relay-sync" disabled={!!busy || st.busy} onclick={() => run("sync", relaySyncNow)}>{t("ui.relay.sync_now")}</button>
        <button type="button" class="btn" data-action="relay-backup" disabled={!!busy || st.busy} onclick={() => run("backup", relayBackupNow)}>{t("ui.relay.backup_now")}</button>
      </p>
    {/if}
    {#if note}<p class="notice err" role="alert">{note}</p>{/if}

    {#if st.restore_unfinished}
      <!-- Finish or Undo above first -->
    {:else if restoreOpen || st.restoring}
      <Restore onclose={() => { restoreOpen = false; refresh(); }} />
    {:else}
      <p class="buttons">
        <button type="button" class="btn" data-action="restore-open" disabled={!!busy} onclick={() => (restoreOpen = true)}>{t("ui.restore.open")}</button>
      </p>
    {/if}

    <details class="what">
      <summary>{t("ui.relay.what_title")}</summary>
      <ul>
        <li>{t("ui.relay.what_phone")}</li>
        <li>{t("ui.relay.what_pc")}</li>
        <li>{t("ui.relay.what_backup")}</li>
        <li>{t("ui.relay.what_private")}</li>
        <li>{t("ui.relay.what_not")}</li>
      </ul>
    </details>

    <details class="what">
      <summary>{t("ui.relay.advanced")}</summary>
      <p class="hint">{t("ui.relay.where")}</p>
      <label class="check"><input type="radio" name="relay-backend" checked={st.backend === "gdrive"} disabled={st.enabled || !!busy} onchange={() => run("backend", () => relaySet({ backend: "gdrive" }))} /> {t("ui.relay.where_gdrive")}</label>
      <label class="check"><input type="radio" name="relay-backend" checked={st.backend === "folder"} disabled={st.enabled || !!busy} onchange={() => run("backend", () => relaySet({ backend: "folder" }))} /> {t("ui.relay.where_folder")}</label>
      {#if st.backend === "folder"}
        <input type="text" class="wide" aria-label={t("ui.relay.folder")} placeholder={t("ui.relay.folder_ph")} value={st.folder ?? ""} disabled={st.enabled}
          onchange={(e) => run("folder", () => relaySet({ folder: e.currentTarget.value }))} />
      {/if}
      <p class="hint">{t("ui.relay.own_client_hint")}</p>
      <input type="text" class="wide" aria-label={t("ui.relay.client_id")} placeholder={st.google.own_client_id ?? t("ui.relay.client_id")} bind:value={clientId} />
      <input type="password" class="wide" aria-label={t("ui.relay.client_secret")} placeholder={t("ui.relay.client_secret")} bind:value={clientSecret} autocomplete="off" />
      <p class="buttons">
        <button type="button" class="btn" disabled={!!busy || !clientId.trim()} onclick={() => run("client", async () => { const s = await googleSetClient(clientId, clientSecret); clientId = clientSecret = ""; return s; })}>{t("ui.relay.client_save")}</button>
        {#if st.google.client_source === "own"}
          <button type="button" class="btn" disabled={!!busy} onclick={() => run("client", () => googleSetClient("", ""))}>{t("ui.relay.client_reset")}</button>
        {/if}
      </p>
      {#if st.key_id}<p class="hint">{t("ui.relay.key_id")} <code>{st.key_id}</code>{#if st.old_keys}{" · "}{t("ui.relay.old_keys", { count: st.old_keys })}{/if}</p>{/if}
    </details>
  {/if}
</fieldset>

<style>
  .check { display: flex; gap: 8px; align-items: center; margin: 6px 0; }
  .account { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
  .facts { display: grid; grid-template-columns: max-content 1fr; gap: 2px 12px; margin: 8px 0; }
  .facts dt { opacity: 0.75; }
  .facts dd { margin: 0; }
  .notice p { margin: 4px 0; }
  .buttons { display: flex; flex-wrap: wrap; gap: 8px; }
  .what { margin-top: 10px; }
  .what ul { margin: 6px 0; padding-left: 1.2em; display: grid; gap: 4px; font-size: 0.92em; }
  .wide { display: block; width: 100%; max-width: 420px; margin: 4px 0; }
</style>
