<script lang="ts">
  // One storyteller ("soul"): what the owner writes, checked here as they type and again
  // by the pipeline. "Rewrite yesterday with this soul" uses the configured provider with
  // the same cloud approval rules as every episode; nothing is saved by a preview.
  import { untrack } from "svelte";
  import { soulPreview, soulSave } from "../api";
  import { LANGS, t } from "../i18n.svelte";
  import type { Episode, Soul, SoulDraft } from "../types";
  import FieldError from "./FieldError.svelte";
  import ListArea from "./ListArea.svelte";

  let { draft, oldSlug = null, onsaved, oncancel }: {
    draft: SoulDraft; oldSlug?: string | null; onsaved: (s: Soul) => void; oncancel: () => void;
  } = $props();

  // same limits as pipeline/pipestory/souls.py
  const LIMITS = { name: 40, description: 160, personality: 2000, item: 200, always: 10, never: 10, avoid_topics: 20, examples: 6 } as const;
  const LISTS = ["always", "never", "avoid_topics", "examples"] as const;
  // an example, never a value that looks filled in (lighter, italic, "e.g.")
  const eg = (x: string) => t("ui.common.eg", { x });

  let s: SoulDraft = $state(untrack(() => structuredClone($state.snapshot(draft)) as SoulDraft));
  let serverErrors: Record<string, string> = $state({});
  let saving = $state(false);
  let previewing = $state(false);
  let preview: { episode?: Episode; message?: string } | null = $state(null);

  // i18n: derived (the lines below are recomputed when the language changes)
  const local = $derived.by(() => {
    const e: Record<string, string> = {};
    if (!s.name.trim()) e.name = t("cli.soul.err_name"); // i18n: derived
    for (const k of ["name", "description", "personality"] as const) if (s[k].length > LIMITS[k]) e[k] = t("cli.soul.err_long", { n: LIMITS[k] }); // i18n: derived
    for (const k of LISTS) {
      if (s[k].length > LIMITS[k]) e[k] = t("cli.soul.err_items", { n: LIMITS[k] }); // i18n: derived
      else if (s[k].some((x) => x.length > LIMITS.item)) e[k] = t("cli.soul.err_item_long", { n: LIMITS.item }); // i18n: derived
    }
    return e;
  });
  const errors = $derived({ ...serverErrors, ...local });
  const valid = $derived(Object.keys(local).length === 0);

  async function save() {
    if (!valid) return;
    saving = true;
    try {
      const r = await soulSave($state.snapshot(s) as SoulDraft, oldSlug);
      serverErrors = r.errors ?? {};
      if (r.ok && r.soul) onsaved(r.soul);
    } catch (e) {
      serverErrors = { _: String(e) };
    } finally {
      saving = false;
    }
  }

  async function runPreview() {
    if (!valid) return;
    previewing = true;
    preview = null;
    try {
      const r = await soulPreview($state.snapshot(s) as SoulDraft);
      serverErrors = r.errors ?? {};
      preview = r.ok ? { episode: r.episode } : { message: r.message ?? Object.values(r.errors ?? {}).join(" ") };
    } catch (e) {
      preview = { message: String(e) };
    } finally {
      previewing = false;
    }
  }
</script>

<div class="editor" data-testid="soul-editor">
  <h3 class="sub">{oldSlug ? t("ui.souls.editing", { name: s.name || oldSlug }) : t("ui.souls.new_title")}</h3>
  <div class="grid2">
    <div>
      <label for="soul-name">{t("ui.souls.name")}<span class="req" data-required="soul-name">{t("ui.settings.required")}</span> <small>{s.name.length}/{LIMITS.name}</small></label>
      <input id="soul-name" bind:value={s.name} maxlength={LIMITS.name + 20} placeholder={eg(t("ui.souls.name_ph"))} aria-invalid={!!errors.name} />
      <FieldError {errors} name="name" />
    </div>
    <div>
      <label for="soul-lang">{t("ui.souls.language")}</label>
      <select id="soul-lang" bind:value={s.language}>
        <option value="">{t("ui.souls.language_default")}</option>
        {#each LANGS as l (l.code)}<option value={l.code}>{l.name}</option>{/each}
      </select>
      <FieldError {errors} name="language" />
    </div>
  </div>
  <label for="soul-desc">{t("ui.souls.description")} <small>{s.description.length}/{LIMITS.description}</small></label>
  <input id="soul-desc" bind:value={s.description} placeholder={eg(t("ui.souls.description_ph"))} />
  <FieldError {errors} name="description" />
  <label for="soul-personality">{t("ui.souls.personality")} <small>{s.personality.length}/{LIMITS.personality}</small></label>
  <textarea id="soul-personality" rows="5" bind:value={s.personality} placeholder={eg(t("ui.souls.personality_ph"))}></textarea>
  <FieldError {errors} name="personality" />
  <div class="grid2">
    <div>
      <label for="soul-always">{t("ui.souls.always")}</label>
      <ListArea id="soul-always" bind:value={s.always} placeholder={eg(t("ui.souls.always_ph"))} />
      <FieldError {errors} name="always" />
    </div>
    <div>
      <label for="soul-never">{t("ui.souls.never")}</label>
      <ListArea id="soul-never" bind:value={s.never} placeholder={eg(t("ui.souls.never_ph"))} />
      <FieldError {errors} name="never" />
    </div>
    <div>
      <label for="soul-avoid">{t("ui.souls.avoid")}</label>
      <ListArea id="soul-avoid" bind:value={s.avoid_topics} placeholder={eg(t("ui.settings.profile.avoid_ph"))} />
      <p class="hint">{t("ui.souls.avoid_hint")}</p>
      <FieldError {errors} name="avoid_topics" />
    </div>
    <div>
      <label for="soul-examples">{t("ui.souls.examples")}</label>
      <ListArea id="soul-examples" bind:value={s.examples} placeholder={eg(t("ui.souls.examples_ph"))} />
      <FieldError {errors} name="examples" />
    </div>
  </div>
  <label class="toggle" for="soul-emoji"><input id="soul-emoji" type="checkbox" bind:checked={s.emoji} /> {t("ui.souls.emoji")}</label>
  <p class="hint">{t("ui.souls.safety")}</p>
  <FieldError {errors} name="slug" />
  <FieldError {errors} name="_" />

  <div class="row">
    <button type="button" class="btn primary" data-action="save-soul" disabled={!valid || saving} onclick={save}>{saving ? t("ui.common.saving") : t("ui.souls.save")}</button>
    <button type="button" class="btn" data-action="preview-soul" disabled={!valid || previewing} onclick={runPreview}>{previewing ? t("ui.souls.previewing") : t("ui.souls.preview")}</button>
    <button type="button" class="btn" onclick={oncancel}>{t("ui.common.cancel")}</button>
  </div>
  {#if previewing}<p class="hint" role="status">{t("ui.souls.preview_wait")}</p>{/if}
  {#if preview}
    <div class="preview" data-testid="soul-preview" aria-live="polite">
      {#if preview.episode}
        {@const ep = preview.episode}
        <p class="eyebrow">{t("ui.souls.preview_of", { date: ep.date_label })} · {ep.validation_status}</p>
        <h4>{ep.title}</h4>
        <p class="dek">{ep.dek}</p>
        <p>{ep.hook}</p>
        {#if ep.acts[0]}<p><b>{ep.acts[0].kicker}</b> · {ep.acts[0].paragraphs[0]}</p>{/if}
        {#if ep.validation_status === "template" && ep.fallback_reason}<p class="hint">{t("ui.episode.template_notice", { reason: ep.fallback_reason })}</p>{/if}
      {:else}
        <p class="notice">{preview.message}</p>
      {/if}
    </div>
  {/if}
</div>

<style>
  .editor { display: grid; gap: 4px; }
  .editor small { color: var(--ink-2); font-family: var(--mono); font-weight: 400; }
  .preview { margin-top: 10px; border-left: 3px solid var(--rail); padding: 4px 0 4px 14px; }
  .preview h4 { font-family: var(--serif-d); font-weight: 400; font-size: 1.4rem; margin: 4px 0; }
</style>
