<script lang="ts">
  // Settings → Storytellers (docs/SOULS.md): the built-in voices and the owner's own
  // storytellers ("souls"), each a readable file in <data folder>/souls/<name>.md.
  import { onMount } from "svelte";
  import { soulDelete, soulDuplicate, soulExport, soulImport, soulList, soulShow } from "../api";
  import { msg, t, tm, type Msg } from "../i18n.svelte";
  import type { Soul, SoulDraft } from "../types";
  import SoulEditor from "./SoulEditor.svelte";
  import Icon from "../Icon.svelte";
  import { storytellerMark } from "../feed";

  let { defaultVoice = "roast", onchanged }: { defaultVoice?: string; onchanged?: () => void } = $props();

  let souls: Soul[] = $state([]);
  let folder = $state("");
  let editing: { draft: SoulDraft; oldSlug: string | null } | null = $state(null);
  let note: Msg | string = $state("");
  let err: Msg | string = $state("");
  let confirmDelete: string | null = $state(null);
  let exported: string | null = $state(null);
  let fileInput: HTMLInputElement | undefined = $state();

  const EMPTY: SoulDraft = { slug: "", name: "", description: "", personality: "", always: [], never: [], avoid_topics: [], examples: [], emoji: false, language: "", version: 1 };

  async function load() {
    try {
      const r = await soulList();
      souls = r.souls;
      folder = r.folder;
      err = "";
    } catch (e) {
      err = String(e);
    }
  }

  async function edit(slug: string) {
    note = err = "";
    const r = await soulShow(slug).catch((e) => ({ ok: false, message: String(e) }) as { ok: boolean; soul?: Soul; message?: string });
    if (r.ok && r.soul) editing = { draft: { ...r.soul }, oldSlug: slug };
    else err = r.message ?? "";
  }

  async function duplicate(slug: string) {
    note = err = "";
    const r = await soulDuplicate(slug).catch((e) => ({ ok: false, message: String(e) }) as { ok: boolean; soul?: Soul; message?: string });
    if (r.ok && r.soul) editing = { draft: { ...r.soul, slug: "" }, oldSlug: null };
    else err = r.message ?? "";
  }

  async function remove(s: Soul) {
    if (confirmDelete !== s.slug) {
      confirmDelete = s.slug;
      return;
    }
    confirmDelete = null;
    const r = await soulDelete(s.slug);
    note = r.ok ? msg("ui.souls.deleted", { name: s.name }) : "";
    err = r.ok ? "" : r.message ?? "";
    await load();
    onchanged?.();
  }

  async function doExport(s: Soul) {
    const r = await soulExport(s.slug).catch((e) => ({ ok: false, message: String(e) }) as { ok: boolean; path?: string; message?: string });
    exported = r.ok ? r.path ?? null : null;
    err = r.ok ? "" : r.message ?? "";
  }

  async function reveal() {
    if (!exported) return;
    const core = await import("@tauri-apps/api/core").catch(() => null);
    await core?.invoke("reveal_export", { path: exported }).catch((e: unknown) => (err = String(e)));
  }

  async function pickFile(e: Event) {
    const f = (e.currentTarget as HTMLInputElement).files?.[0];
    if (!f) return;
    note = err = "";
    try {
      const r = await soulImport(await f.text());
      if (r.ok && r.soul) {
        note = msg("ui.souls.imported", { name: r.soul.name });
        await load();
        onchanged?.();
      } else {
        err = Object.values(r.errors ?? {}).join(" ") || msg("ui.souls.import_failed");
      }
    } catch (x) {
      err = String(x);
    } finally {
      if (fileInput) fileInput.value = "";
    }
  }

  async function saved(s: Soul) {
    editing = null;
    note = msg("ui.souls.saved", { name: s.name });
    await load();
    onchanged?.();
  }

  onMount(load);
</script>

<fieldset class="group" data-testid="souls">
  <legend>{t("ui.souls.legend")}</legend>
  <p class="hint">{t("ui.souls.hint")}</p>

  {#if editing}
    <!-- 0.9: the editor is a side panel over the list -->
    <button type="button" class="sheetscrim" tabindex="-1" aria-label={t("ui.common.close")} onclick={() => (editing = null)}></button>
    <div class="sheet soulsheet" role="dialog" aria-modal="true" aria-label={editing.oldSlug ? t("ui.souls.editing", { name: editing.draft.name }) : t("ui.souls.new_title")}>
      <header>
        <button type="button" class="iconbtn" aria-label={t("ui.common.back")} onclick={() => (editing = null)}><Icon name="left" /></button>
        <div class="ht"><div class="crumb">{t("ui.app.settings")} › {t("ui.settings.tab.storytellers")}</div><b>{editing.oldSlug ? editing.draft.name : t("ui.souls.new_title")}</b></div>
      </header>
      <div class="sb"><SoulEditor draft={editing.draft} oldSlug={editing.oldSlug} onsaved={saved} oncancel={() => (editing = null)} /></div>
    </div>
  {/if}
  <ul class="souls">
      {#each souls as s (s.slug)}
        {@const m = storytellerMark(s.slug, s.builtin ? null : s.name)}
        <li data-soul={s.slug} class:builtin={s.builtin}>
          <span class="avatar {m.cls}" aria-hidden="true">{m.letters}</span>
          <div class="who">
            <b>{s.builtin ? t(`ui.voices.${s.slug}`) : s.name}</b>
            {#if s.slug === defaultVoice}<span class="tag">{t("ui.souls.default")}</span>{/if}
            {#if s.builtin}<span class="tag">{t("ui.souls.builtin")}</span>{/if}
            {#if !s.builtin && s.language}<span class="tag">{s.language}</span>{/if}
            <span class="hint">{s.description}</span>
            {#if s.errors && Object.keys(s.errors).length}<span class="field-error">{Object.values(s.errors).join(" ")}</span>{/if}
          </div>
          <div class="actions">
            {#if !s.builtin}<button type="button" class="btn small" data-action="edit" onclick={() => edit(s.slug)}>{t("ui.souls.edit")}</button>{/if}
            <button type="button" class="btn small" data-action="duplicate" onclick={() => duplicate(s.slug)}>{t("ui.souls.duplicate")}</button>
            {#if !s.builtin}
              <button type="button" class="btn small" data-action="export" onclick={() => doExport(s)}>{t("ui.souls.export")}</button>
              <button type="button" class="btn small" data-action="delete" onclick={() => remove(s)}>{confirmDelete === s.slug ? t("ui.souls.delete_confirm") : t("ui.common.delete")}</button>
            {/if}
          </div>
        </li>
      {/each}
    </ul>
    <div class="row">
      <button type="button" class="btn primary" data-action="new-soul" onclick={() => { note = err = ""; editing = { draft: { ...EMPTY }, oldSlug: null }; }}>{t("ui.souls.new")}</button>
      <label class="btn" for="soul-import">{t("ui.souls.import")}</label>
      <input id="soul-import" class="sr-only" type="file" accept=".md,text/markdown,text/plain" bind:this={fileInput} onchange={pickFile} />
    </div>
    {#if folder}<p class="hint">{t("ui.souls.folder", { path: folder })}</p>{/if}
  {#if exported}
    <p class="result" role="status" data-testid="soul-exported">{t("ui.souls.exported", { path: exported })}</p>
    <button type="button" class="btn" onclick={reveal}>{t("ui.lookback.reveal")}</button>
  {/if}
  {#if note}<p class="result" role="status">{tm(note)}</p>{/if}
  {#if err}<p class="notice err" role="alert">{tm(err)}</p>{/if}
</fieldset>

<style>
  .souls { list-style: none; padding: 0; margin: 4px 0 14px; display: grid; }
  .souls li { display: flex; flex-wrap: wrap; gap: 8px 14px; justify-content: space-between; align-items: center; border-bottom: 1px solid var(--rule); padding: 14px 0; }
  .souls .avatar { width: 36px; height: 36px; font-size: 13px; }
  .who { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; min-width: 0; flex: 1 1 220px; }
  .who b { font-weight: 500; font-size: 15px; }
  .who .hint { flex-basis: 100%; margin: 0; }
  .tag { font: 600 10.5px var(--sans); letter-spacing: .04em; text-transform: uppercase; border-radius: 999px; padding: 2px 7px; background: var(--bg-3); color: var(--ink-2); }
  .actions { display: flex; flex-wrap: wrap; gap: 6px; }
  label.btn { cursor: pointer; margin: 0 !important; }
  .soulsheet { display: flex; }
</style>
