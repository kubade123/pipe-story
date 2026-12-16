<script lang="ts">
  // Restore from Google Drive (docs/RELAY.md §7.1), in the first-run wizard and in
  // Settings › Sync & backup: sign in → backups found → recovery phrase → pick a day →
  // download (progress, cancel, resumes) → restart on the restored journal.
  import { onDestroy, onMount } from "svelte";
  import { googleConnect, onRestore, relayStatus, restoreCancel, restorePeek, restoreRestart, restoreStart, restoreUnlock } from "../relay";
  import type { RelayStatus, RestorePeek, RestoreProgress, Snapshot, Unreadable } from "../relay";
  import { fmtDateTime, t, tmsg } from "../i18n.svelte";

  let { onclose }: { onclose?: () => void } = $props();

  type Step = "where" | "phrase" | "pick" | "run" | "done";
  let step = $state<Step>("where");
  let st = $state<RelayStatus | null>(null);
  let where = $state<"gdrive" | "folder">("gdrive");
  let folder = $state("");
  let peek = $state<RestorePeek | null>(null);
  let words = $state("");
  let snaps = $state<Snapshot[]>([]);
  let unreadable = $state<Unreadable | null>(null);
  let pick = $state("");
  let replace = $state(false);
  let progress = $state<RestoreProgress | null>(null);
  let stopped = $state(false);
  let files = $state(0);
  let busy = $state(false);
  let note = $state("");
  let off: (() => void) | undefined;

  const connected = $derived(!!st?.google.account);
  const size = (n: number) => (n >= 1e9 ? `${(n / 1e9).toFixed(1)} GB` : n >= 1e6 ? `${Math.round(n / 1e6)} MB` : `${Math.max(0, Math.round(n / 1e3))} KB`);
  const when = (ms: number | null | undefined) => (ms ? fmtDateTime(new Date(ms).toISOString()) : "");
  const pct = $derived(progress && progress.bytes_total ? Math.round((100 * progress.bytes_done) / progress.bytes_total) : 0);

  onMount(async () => {
    try {
      st = await relayStatus();
      if (st.backend === "folder") where = "folder";
      folder = st.folder ?? "";
    } catch (e) {
      note = tmsg(e);
    }
    off = await onRestore((e) => {
      if (e.progress) progress = e.progress;
      if (e.done != null) {
        files = e.done;
        step = "done";
      }
      if (e.error) {
        stopped = true;
        note = e.error === "i18n:ui.restore.err.cancelled" ? "" : tmsg(e.error);
      }
    });
  });
  onDestroy(() => {
    off?.();
    words = "";
  });

  async function act(f: () => Promise<void>) {
    busy = true;
    note = "";
    try {
      await f();
    } catch (e) {
      note = tmsg(e);
    } finally {
      busy = false;
    }
  }

  const connect = () => act(async () => { st = await googleConnect(); });
  const look = () => act(async () => {
    peek = await restorePeek(where, where === "folder" ? folder : undefined);
    if (peek.snapshots && peek.keywrap) step = "phrase";
  });
  const unlock = () => act(async () => {
    const r = await restoreUnlock(words);
    words = "";
    snaps = r.snapshots;
    unreadable = r.unreadable ?? null;
    pick = snaps[0]?.path ?? "";
    step = "pick";
  });
  const start = () => act(async () => {
    stopped = false;
    progress = null;
    await restoreStart(pick, replace);
    step = "run";
  });
</script>

<section class="restore" aria-label={t("ui.restore.title")} data-testid="restore">
  <h3>{t("ui.restore.title")}</h3>

  {#if step === "where"}
    <p>{t("ui.restore.intro")}</p>
    {#if where === "gdrive"}
      {#if connected}
        <p>{t("ui.relay.connected_as", { email: st?.google.account?.email ?? "Google" })}</p>
      {:else}
        <button type="button" class="btn" data-action="restore-connect" disabled={busy || st?.google.configured === false} onclick={connect}>{busy ? t("ui.relay.connecting") : t("ui.relay.connect")}</button>
        {#if st?.google.configured === false}<p class="hint">{t("ui.relay.not_set_up")}</p>{/if}
      {/if}
    {:else}
      <input type="text" class="wide" aria-label={t("ui.relay.folder")} placeholder={t("ui.relay.folder_ph")} bind:value={folder} />
    {/if}
    <details class="what">
      <summary>{t("ui.relay.advanced")}</summary>
      <label class="check"><input type="radio" name="restore-where" checked={where === "gdrive"} onchange={() => (where = "gdrive")} /> {t("ui.relay.where_gdrive")}</label>
      <label class="check"><input type="radio" name="restore-where" checked={where === "folder"} onchange={() => (where = "folder")} /> {t("ui.relay.where_folder")}</label>
    </details>
    {#if peek}
      {#if !peek.snapshots}
        <p class="notice" role="status">{t("ui.restore.none")}</p>
      {:else if !peek.keywrap}
        <p class="notice" role="status">{t("ui.restore.no_phrase")}</p>
      {/if}
    {/if}
    <p class="buttons">
      <button type="button" class="btn primary" data-action="restore-look" disabled={busy || (where === "gdrive" ? !connected : !folder.trim())} onclick={look}>{t("ui.restore.look")}</button>
      {#if onclose}<button type="button" class="btn" onclick={onclose}>{t("ui.common.back")}</button>{/if}
    </p>
  {:else if step === "phrase"}
    <p role="status">{t("ui.restore.found", { count: peek?.snapshots ?? 0, when: when(peek?.newest_ms) })}</p>
    <label class="field">{t("ui.restore.phrase")}
      <textarea rows="4" autocomplete="off" autocapitalize="off" spellcheck="false" placeholder={t("ui.restore.phrase_ph")} bind:value={words}></textarea>
    </label>
    <p class="hint">{t("ui.restore.phrase_hint")}</p>
    <p class="buttons">
      <button type="button" class="btn primary" data-action="restore-unlock" disabled={busy || !words.trim()} onclick={unlock}>{busy ? t("ui.restore.unlocking") : t("ui.restore.unlock")}</button>
      <button type="button" class="btn" onclick={() => { step = "where"; words = ""; }}>{t("ui.common.back")}</button>
    </p>
  {:else if step === "pick"}
    <p>{t("ui.restore.pick")}</p>
    {#if unreadable?.count}
      <p class="notice err" role="alert" data-testid="restore-unreadable">
        {unreadable.newer ? t("ui.restore.unreadable_newer", { count: unreadable.count, when: when(unreadable.newest_ms) }) : t("ui.restore.unreadable", { count: unreadable.count })}
      </p>
    {/if}
    <ul class="snaps">
      {#each snaps as s (s.path)}
        <li><label class="check"><input type="radio" name="restore-snap" checked={pick === s.path} onchange={() => (pick = s.path)} />
          <b>{when(s.created_ms)}</b> · {t("ui.relay.backup_line", { files: s.files, size: size(s.bytes) })}</label></li>
      {/each}
    </ul>
    {#if peek?.data_files}
      <p class="notice">{t("ui.restore.not_empty", { count: peek.data_files })}</p>
      <label class="check"><input type="checkbox" bind:checked={replace} /> {t("ui.restore.replace")}</label>
    {/if}
    <p class="buttons">
      <button type="button" class="btn primary" data-action="restore-start" disabled={busy || !pick || (!!peek?.data_files && !replace)} onclick={start}>{t("ui.restore.start")}</button>
    </p>
  {:else if step === "run"}
    {#if stopped}
      <p role="status">{t("ui.restore.stopped")}</p>
      <p class="buttons">
        <button type="button" class="btn primary" data-action="restore-resume" disabled={busy} onclick={start}>{t("ui.restore.resume")}</button>
      </p>
    {:else}
      <p role="status">{t("ui.restore.running")}</p>
      <progress max="100" value={pct} aria-label={t("ui.restore.title")}></progress>
      {#if progress}<p class="hint">{t("ui.restore.progress", { done: progress.files_done, total: progress.files_total, size: size(progress.bytes_done), all: size(progress.bytes_total) })}</p>{/if}
      <p class="buttons">
        <button type="button" class="btn" data-action="restore-cancel" onclick={() => restoreCancel()}>{t("ui.restore.cancel")}</button>
      </p>
    {/if}
  {:else}
    <p class="ok-text" role="status">✓ {t("ui.restore.done", { count: files })}</p>
    <p>{t("ui.restore.phones")}</p>
    <p class="buttons">
      <button type="button" class="btn primary" data-action="restore-restart" onclick={() => restoreRestart()}>{t("ui.restore.restart")}</button>
    </p>
  {/if}
  {#if note}<p class="notice err" role="alert">{note}</p>{/if}
</section>

<style>
  .restore { border: 1px solid var(--line, #8884); border-radius: 10px; padding: 12px 14px; margin: 10px 0; }
  .restore h3 { margin: 0 0 6px; font-size: 1.05em; }
  .check { display: flex; gap: 8px; align-items: center; margin: 6px 0; }
  .buttons { display: flex; flex-wrap: wrap; gap: 8px; }
  .field { display: grid; gap: 4px; }
  textarea { width: 100%; max-width: 560px; font-family: ui-monospace, monospace; }
  .snaps { list-style: none; padding: 0; margin: 6px 0; }
  .wide { display: block; width: 100%; max-width: 420px; margin: 4px 0; }
  progress { width: 100%; max-width: 420px; }
</style>
