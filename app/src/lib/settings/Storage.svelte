<script lang="ts">
  // Settings › Storage: the data folder (where it is, how big, move it, delete the old one
  // after a move) and how long each kind of data is kept, with the space it uses now.
  // Moving and deleting are actions (data-nosave); the "keep for" numbers autosave like
  // every other setting (pipestory.toml).
  import { onMount } from "svelte";
  import { pickFolder, storageDeleteOld, storageInfo, storageMove, type StorageInfo } from "../api";
  import { msg, t, tm, type Msg } from "../i18n.svelte";
  import type { SettingsValues } from "../settings-types";
  import Row from "./Row.svelte";

  let { values = $bindable(), errors = {} }: { values: SettingsValues; errors?: Record<string, string> } = $props();

  let info = $state<StorageInfo | null>(null);
  let moving = $state(false); // the form is open
  let busy = $state(false);
  let target = $state("");
  let error: Msg | string = $state("");
  let note: Msg | string = $state("");
  let confirmDelete = $state(false);

  async function load() {
    try {
      info = await storageInfo();
    } catch {
      /* the sizes are a nicety: the settings still work without them */
    }
  }
  onMount(load);
  // the numbers change what is kept, so the sizes are re-read when the page is opened again
  const size = (n: number) => (n >= 1e9 ? `${(n / 1e9).toFixed(1)} GB` : n >= 1e6 ? `${Math.round(n / 1e6)} MB` : `${Math.max(0, Math.round(n / 1e3))} KB`);
  const used = (n: number | undefined) => t("ui.storage.used", { size: size(n ?? 0) });

  async function browse() {
    const p = await pickFolder().catch(() => null);
    if (p) target = p;
  }

  async function move() {
    if (!target.trim() || busy) return;
    busy = true;
    error = note = "";
    try {
      const r = await storageMove(target.trim());
      if (r.ok) {
        note = msg(r.reused_incomplete ? "ui.storage.moved_reused" : "ui.storage.moved", { path: r.home ?? target });
        moving = false;
        target = "";
      } else error = msg("ui.storage.move_failed", { error: r.error ?? "" });
    } catch (e) {
      error = msg("ui.storage.move_failed", { error: String(e instanceof Error ? e.message : e) });
    } finally {
      busy = false;
      await load();
    }
  }

  async function deleteOld() {
    if (!confirmDelete) {
      confirmDelete = true;
      return;
    }
    confirmDelete = false;
    busy = true;
    const r = await storageDeleteOld().catch((e) => ({ ok: false, error: String(e) }));
    busy = false;
    note = r.ok ? msg("ui.storage.deleted_old") : "";
    error = r.ok ? "" : msg("ui.storage.move_failed", { error: r.error ?? "" });
    await load();
  }
</script>

<div class="sgroup" data-testid="storage-folder" data-nosave>
  <h2>{t("ui.storage.folder")}</h2>
  <p class="gd">{t("ui.storage.hint")}</p>
  <Row label={t("ui.storage.folder")} hint={info ? t("ui.storage.size", { size: size(info.usage.total), free: size(info.free) }) : t("ui.storage.folder_hint")} for="st-home" wide>
    <div class="row"><input id="st-home" value={info?.home ?? ""} readonly data-testid="storage-home" />
      <button type="button" class="btn small" data-action="storage-move" disabled={busy || !info || info.fixed_by_env} onclick={() => { moving = !moving; error = note = ""; }}>{t("ui.storage.move")}</button></div>
  </Row>
  {#if info?.fixed_by_env}<p class="hint" data-testid="storage-env">{t("ui.storage.fixed_by_env")}</p>{/if}
  {#if moving}
    <div class="sblock" data-testid="storage-move-form">
      <label for="st-target">{t("ui.storage.move_to")}</label>
      <div class="row">
        <input id="st-target" bind:value={target} placeholder={t("ui.storage.move_ph")} disabled={busy} onkeydown={(e) => { if (e.key === "Enter") { e.preventDefault(); move(); } }} />
        <button type="button" class="btn small" data-action="storage-browse" disabled={busy} onclick={browse}>{t("ui.storage.browse")}</button>
      </div>
      <p class="hint">{t("ui.storage.move_note")}</p>
      <div class="row">
        <button type="button" class="btn small primary" data-action="storage-move-go" disabled={busy || !target.trim()} onclick={move}>{t("ui.storage.move_go")}</button>
        <button type="button" class="btn small" disabled={busy} onclick={() => { moving = false; error = ""; }}>{t("ui.storage.move_cancel")}</button>
      </div>
    </div>
  {/if}
  <div class="sblock" aria-live="polite">
    {#if error}<p class="notice err" role="alert" data-testid="storage-error">{tm(error)}</p>{/if}
    {#if note}<p class="notice" data-testid="storage-note">{tm(note)}</p>{/if}
  </div>
  {#if info?.previous}
    <Row label={t("ui.storage.old")} hint={t("ui.storage.old_hint", { path: info.previous })} testid="storage-old">
      <button type="button" class="btn small danger" data-action="storage-delete-old" disabled={busy} onclick={deleteOld}>{confirmDelete ? t("ui.storage.delete_old_confirm") : t("ui.storage.delete_old")}</button>
    </Row>
  {/if}
</div>

<div class="sgroup" data-testid="storage-keep">
  <h2>{t("ui.storage.keep")}</h2>
  <p class="gd">{t("ui.storage.keep_hint")}</p>
  <Row label={t("ui.storage.raw")} hint={`${t("ui.storage.raw_hint")} ${used(info?.usage.raw)}`} for="st-raw" field="retention_bronze_days" {errors}>
    <input id="st-raw" class="short" type="number" min="1" max="3650" bind:value={values.retention_bronze_days} /> {t("ui.storage.days")}
  </Row>
  <Row label={t("ui.storage.audio")} hint={`${t("ui.storage.audio_hint")} ${used(info?.usage.audio)}`} for="v-keep" field="voice.keep_audio_days" {errors}>
    <input id="v-keep" class="short" type="number" min="1" max="3650" bind:value={values.voice!.keep_audio_days} /> {t("ui.storage.days")}
  </Row>
  <Row label={t("ui.storage.shots_unchosen")} hint={`${t("ui.storage.shots_unchosen_hint")} ${used(info?.usage.shots_unchosen)}`} for="st-un" field="screenshots.keep_unchosen_days" {errors}>
    <input id="st-un" class="short" type="number" min="0" max="3650" bind:value={values.screenshots!.keep_unchosen_days} /> {t("ui.storage.days")}
  </Row>
  <Row label={t("ui.storage.shots_chosen")} hint={`${t("ui.storage.shots_chosen_hint")} ${used(info?.usage.shots_chosen)}`} for="st-ch" field="screenshots.keep_chosen_days" {errors}>
    <input id="st-ch" class="short" type="number" min="0" max="3650" bind:value={values.screenshots!.keep_chosen_days} /> {t("ui.storage.days")}
  </Row>
</div>
