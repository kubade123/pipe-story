<script lang="ts">
  // Settings → Storytellers (docs/SOULS.md): the built-in voices and the owner's own
  // storytellers ("souls"), each a readable file in <data folder>/souls/<name>.md.
  import { onMount } from "svelte";
  import { soulDelete, soulDuplicate, soulExport, soulImport, soulList, soulShow } from "../api";
  import { t } from "../i18n.svelte";
  import type { Soul, SoulDraft } from "../types";
  import SoulEditor from "./SoulEditor.svelte";
  import MyStyle from "./MyStyle.svelte";

  let { defaultVoice = "roast", onchanged }: { defaultVoice?: string; onchanged?: () => void } = $props();

  let souls: Soul[] = $state([]);
  let folder = $state("");
  let editing: { draft: SoulDraft; oldSlug: string | null } | null = $state(null);
  let msg = $state("");
  let err = $state("");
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
    msg = err = "";
    const r = await soulShow(slug).catch((e) => ({ ok: false, message: String(e) }) as { ok: boolean; soul?: Soul; message?: string });
    if (r.ok && r.soul) editing = { draft: { ...r.soul }, oldSlug: slug };
    else err = r.message ?? "";
  }

  async function duplicate(slug: string) {
    msg = err = "";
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
    msg = r.ok ? t("ui.souls.deleted", { name: s.name }) : "";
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
    msg = err = "";
    try {
      const r = await soulImport(await f.text());
      if (r.ok && r.soul) {
        msg = t("ui.souls.imported", { name: r.soul.name });
        await load();
        onchanged?.();
      } else {
        err = Object.values(r.errors ?? {}).join(" ") || t("ui.souls.import_failed");
      }
    } catch (x) {
      err = String(x);
    } finally {
      if (fileInput) fileInput.value = "";
    }
  }

  async function saved(s: Soul) {
    editing = null;
    msg = t("ui.souls.saved", { name: s.name });
    await load();
    onchanged?.();
  }

  onMount(load);
</script>

<fieldset class="group" data-testid="souls">
  <legend>{t("ui.souls.legend")}</legend>
  <p class="hint">{t("ui.souls.hint")}</p>

  {#if editing}
    <SoulEditor draft={editing.draft} oldSlug={editing.oldSlug} onsaved={saved} oncancel={() => (editing = null)} />
  {:else}
    <ul class="souls">
      {#each souls as s (s.slug)}
        <li data-soul={s.slug} class:builtin={s.builtin}>
          <div class="who">
            <b>{s.builtin ? t(`ui.voices.${s.slug}`) : s.name}</b>
            {#if s.slug === defaultVoice}<span class="tag">{t("ui.souls.default")}</span>{/if}
            {#if s.builtin}<span class="tag">{t("ui.souls.builtin")}</span>{/if}
            {#if !s.builtin && s.language}<span class="tag">{s.language}</span>{/if}
            <span class="hint">{s.description}</span>
            {#if s.errors && Object.keys(s.errors).length}<span class="field-error">{Object.values(s.errors).join(" ")}</span>{/if}
          </div>
          <div class="actions">
            {#if !s.builtin}<button type="button" class="btn" data-action="edit" onclick={() => edit(s.slug)}>{t("ui.souls.edit")}</button>{/if}
            <button type="button" class="btn" data-action="duplicate" onclick={() => duplicate(s.slug)}>{t("ui.souls.duplicate")}</button>
            {#if !s.builtin}
              <button type="button" class="btn" data-action="export" onclick={() => doExport(s)}>{t("ui.souls.export")}</button>
              <button type="button" class="btn" data-action="delete" onclick={() => remove(s)}>{confirmDelete === s.slug ? t("ui.souls.delete_confirm") : t("ui.common.delete")}</button>
            {/if}
          </div>
        </li>
      {/each}
    </ul>
    <div class="row">
      <button type="button" class="btn primary" data-action="new-soul" onclick={() => { msg = err = ""; editing = { draft: { ...EMPTY }, oldSlug: null }; }}>{t("ui.souls.new")}</button>
      <label class="btn" for="soul-import">{t("ui.souls.import")}</label>
      <input id="soul-import" class="sr-only" type="file" accept=".md,text/markdown,text/plain" bind:this={fileInput} onchange={pickFile} />
    </div>
    {#if folder}<p class="hint">{t("ui.souls.folder", { path: folder })}</p>{/if}
  {/if}
  {#if !editing}<MyStyle {souls} />{/if}
  {#if exported}
    <p class="result" role="status" data-testid="soul-exported">{t("ui.souls.exported", { path: exported })}</p>
    <button type="button" class="btn" onclick={reveal}>{t("ui.lookback.reveal")}</button>
  {/if}
  {#if msg}<p class="result" role="status">{msg}</p>{/if}
  {#if err}<p class="notice err" role="alert">{err}</p>{/if}
</fieldset>

<style>
  .souls { list-style: none; padding: 0; margin: 8px 0; display: grid; gap: 8px; }
  .souls li { display: flex; flex-wrap: wrap; gap: 8px; justify-content: space-between; align-items: center; border: 1px solid var(--rule); border-radius: 6px; padding: 8px 10px; }
  .who { display: flex; flex-wrap: wrap; gap: 6px; align-items: baseline; min-width: 0; flex: 1 1 240px; }
  .who .hint { flex-basis: 100%; margin: 0; }
  .tag { font: 600 .65rem var(--mono); border: 1px solid var(--rule); border-radius: 999px; padding: 0 6px; color: var(--ink-2); }
  .actions { display: flex; flex-wrap: wrap; gap: 6px; }
  label.btn { cursor: pointer; }
</style>
