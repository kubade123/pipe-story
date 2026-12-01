<script lang="ts">
  // Settings → Storytellers → "Write like me" (docs/I18N.md): the owner pastes how they talk
  // (or picks a voice-note transcript). Kept only in <data folder>/style/<lang>.md on this PC;
  // the storyteller borrows the register, code-switching and fillers, never the content.
  import { onMount } from "svelte";
  import { stylePreview, styleSave, styleShow, styleToggle, styleTranscripts, type StyleInfo } from "../api";
  import { LANGS, msg, t, tm, type Msg } from "../i18n.svelte";
  import { BUILTIN_VOICES, type Episode, type Soul } from "../types";

  let { souls = [] }: { souls?: Soul[] } = $props();

  let info: StyleInfo | null = $state(null);
  let lang = $state("");
  let text = $state("");
  let busy = $state("");
  let note: Msg | string = $state("");
  let err = $state("");
  let transcripts: { date: string; time: string; text: string }[] | null = $state(null);
  let preview: Episode | null = $state(null);
  let voice = $state("roast");

  const voices = $derived([...BUILTIN_VOICES.map((v) => ({ id: v as string, name: t(`ui.voices.${v}`) })), ...souls.filter((s) => !s.builtin).map((s) => ({ id: s.slug, name: s.name }))]);

  // Only the latest load applies, and it never overwrites what the owner typed meanwhile
  // (opening the panel and switching the language both load; typing right away used to
  // be wiped by a load that finished later, and saving then deleted the sample).
  let seq = 0;
  let dirty = false;

  async function load(l?: string) {
    const my = ++seq;
    try {
      const r = await styleShow(l);
      if (my !== seq) return;
      info = r;
      lang = r.lang;
      if (!dirty) text = r.text;
      err = "";
    } catch (e) {
      err = String(e);
    }
  }

  async function save() {
    busy = "save";
    try {
      await styleSave(lang, text);
      note = text.trim() ? msg("ui.style.saved") : msg("ui.style.deleted");
      dirty = false;
      await load(lang);
    } catch (e) {
      err = String(e);
    } finally {
      busy = "";
    }
  }

  async function toggle(id: string, on: boolean) {
    if (!info) return;
    info.off_for = await styleToggle(id, on);
  }

  async function pickTranscripts() {
    transcripts = await styleTranscripts().catch(() => []);
  }

  async function runPreview() {
    busy = "preview";
    preview = null;
    note = "";
    try {
      const r = await stylePreview(voice);
      if (r.ok && r.episode) preview = r.episode;
      else err = r.message ?? "";
    } catch (e) {
      err = String(e);
    } finally {
      busy = "";
    }
  }

  onMount(() => load());
</script>

<div class="mystyle" data-testid="my-style">
  <h3 class="sub">{t("ui.style.title")}</h3>
  <p class="hint">{t("ui.style.hint")}</p>
  <div class="row">
    <label for="style-lang">{t("ui.style.language")}</label>
    <select id="style-lang" bind:value={lang} onchange={() => { dirty = false; load(lang); }}>
      {#each LANGS as l (l.code)}<option value={l.code}>{l.name}</option>{/each}
    </select>
  </div>
  <label for="style-text">{t("ui.style.label")}</label>
  <textarea id="style-text" rows="6" bind:value={text} oninput={() => (dirty = true)} maxlength="8000" placeholder={t("ui.common.eg", { x: t("ui.style.placeholder") })}></textarea>
  <div class="row">
    <button type="button" class="btn" data-action="style-transcripts" onclick={pickTranscripts}>{t("ui.style.transcripts")}</button>
    <button type="button" class="btn primary" data-action="style-save" disabled={busy !== ""} onclick={save}>{t("ui.style.save")}</button>
  </div>
  {#if transcripts}
    {#if transcripts.length}
      <ul class="transcripts">
        {#each transcripts as tr, i (i)}
          <li><button type="button" class="linkish" onclick={() => { text = (text ? text + "\n\n" : "") + tr.text; dirty = true; transcripts = null; }}>{tr.date} {tr.time}</button> {tr.text.slice(0, 90)}…</li>
        {/each}
      </ul>
    {:else}
      <p class="hint">{t("ui.style.no_transcripts")}</p>
    {/if}
  {/if}
  <p class="hint">{t("ui.style.private", { path: info?.path ?? "" })}</p>
  {#if info?.card}
    {@const c = info.card}
    <div class="card" data-testid="style-card">
      <b>{t("ui.style.card")}</b>
      <ul>
        {#if c.self}<li>{t("ui.style.self", { word: c.self })}{c.address ? ` · ${t("ui.style.address", { word: c.address })}` : ""}</li>{/if}
        <li>{t(`ui.style.switching_${c.code_switching}`)}{c.english_phrases.length ? `: ${c.english_phrases.join(", ")}` : ""}</li>
        {#if c.fillers.length}<li>{t("ui.style.fillers", { list: c.fillers.join(", ") })}</li>{/if}
        <li>{t("ui.style.sentences", { n: c.avg_sentence_words })}</li>
      </ul>
    </div>
    <fieldset class="voices">
      <legend>{t("ui.style.use_for")}</legend>
      {#each voices as v (v.id)}
        <label class="toggle"><input type="checkbox" checked={!info.off_for.includes(v.id)} onchange={(e) => toggle(v.id, e.currentTarget.checked)} /> {v.name}</label>
      {/each}
    </fieldset>
    <div class="row">
      <select id="style-voice" bind:value={voice} aria-label={t("ui.style.preview_voice")}>
        {#each voices as v (v.id)}<option value={v.id}>{v.name}</option>{/each}
      </select>
      <button type="button" class="btn" data-action="style-preview" disabled={busy !== ""} onclick={runPreview}>{busy === "preview" ? t("ui.souls.previewing") : t("ui.style.preview")}</button>
    </div>
  {/if}
  {#if preview}
    <div class="preview" data-testid="style-preview">
      <p class="eyebrow">{t("ui.souls.preview_of", { date: preview.date_label })} · {preview.validation_status}</p>
      <h4>{preview.title}</h4>
      <p>{preview.hook}</p>
      {#if preview.acts[0]}<p>{preview.acts[0].paragraphs.join(" ")}</p>{/if}
    </div>
  {/if}
  {#if note}<p class="result" role="status">{tm(note)}</p>{/if}
  {#if err}<p class="notice err" role="alert">{err}</p>{/if}
</div>

<style>
  .mystyle { display: grid; gap: 6px; border-top: 1px solid var(--rule); margin-top: 12px; padding-top: 12px; }
  .transcripts { list-style: none; padding: 0; margin: 0; font-size: .85rem; }
  .voices { border: 0; padding: 0; display: flex; flex-wrap: wrap; gap: 4px 14px; }
  .preview { border-left: 3px solid var(--rail); padding-left: 12px; }
  .preview h4 { font-family: var(--serif-d); font-weight: 400; font-size: 1.3rem; margin: 4px 0; }
</style>
