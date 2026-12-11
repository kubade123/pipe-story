<script lang="ts">
  // "Moment of the day" (pipeline/pipestory/moments.py): the day's 2-3 moments as cards:
  // kind chip, short title, the storyteller's caption, up to four pictures (the episode's
  // screenshots/cards and the owner's own pictures, same thumbnails as the polaroids), the
  // voice-note line and the song playing then. On the PC a moment can be starred or
  // discarded ("buang"); the phone shows them read-only.
  import { onMount } from "svelte";
  import PhotoFace from "./PhotoFace.svelte";
  import { msg, t, tl, tm, type Msg } from "./i18n.svelte";
  import { photoSrc } from "./photos";
  import { shortDate } from "./text";
  import type { Moment, Photo } from "./types";

  let {
    moments,
    date,
    lang = "en",
    readonly = false,
    compact = false,
    onchange,
    onopen,
  }: {
    moments: Moment[];
    date: string;
    /** the story language (kind chips follow the story, buttons the app) */
    lang?: string;
    readonly?: boolean;
    /** Home: smaller cards and an "open the episode" link */
    compact?: boolean;
    onchange?: (moments: Moment[]) => void;
    onopen?: (date: string) => void;
  } = $props();

  const S = $derived(tl(lang));
  let busy = $state("");
  let error: Msg | string = $state("");
  // the last discarded moment, for Undo
  let undo: Moment | null = $state(null);
  let srcs: Record<string, string> = $state({});

  const shownList = $derived(moments.filter((m) => m.state !== "discarded"));
  const photos = (m: Moment) => m.media.filter((x) => x.type === "photo").map((x) => (x as { photo: Photo }).photo).slice(0, 4);
  const pkey = (p: Photo) => `${p.kind}:${p.photo_id ?? p.shot_id ?? p.beat_id}`;

  function load() {
    for (const m of moments)
      for (const p of photos(m))
        photoSrc(date, p, "thumb")?.then((u) => (srcs = { ...srcs, [pkey(p)]: u })).catch(() => null);
  }
  onMount(load);

  async function set(m: Moment, state: Moment["state"]) {
    busy = m.moment_id;
    error = "";
    try {
      const { momentSet } = await import("./api");
      const r = await momentSet(m.moment_id, state);
      if (!r.ok) throw new Error(r.message ?? "");
      undo = state === "discarded" ? m : null;
      onchange?.(r.moments ?? moments.map((x) => (x.moment_id === m.moment_id ? { ...x, state } : x)));
    } catch (e) {
      error = (e as Error).message || msg("ui.errors.stopped", { code: 1 });
    } finally {
      busy = "";
    }
  }
</script>

{#if shownList.length || undo}
  <section class="moments" class:compact data-testid="moments" aria-label={t(shownList.length > 1 ? "ui.moments.title_many" : "ui.moments.title")}>
    <h2 class="eyebrow">{t(shownList.length > 1 ? "ui.moments.title_many" : "ui.moments.title")}</h2>
    <div class="grid">
      {#each shownList as m (m.moment_id)}
        {@const pics = photos(m)}
        {@const voice = m.media.find((x) => x.type === "voice")}
        {@const song = m.media.find((x) => x.type === "song")}
        <article class="card k-{m.kind}" data-testid="moment" data-kind={m.kind} data-state={m.state}>
          {#if pics.length}
            <div class="pics n{pics.length}">
              {#each pics as p (pkey(p))}<div class="pic"><PhotoFace photo={p} src={srcs[pkey(p)] ?? null} /></div>{/each}
            </div>
          {/if}
          <div class="body">
            <div class="meta"><span class="chip">{S(`story.moments.kind.${m.kind}`)}</span><span class="time">{m.start === m.end ? m.start : `${m.start}–${m.end}`}</span></div>
            <h3>{m.title}</h3>
            <p class="cap">{m.caption}</p>
            {#if voice && voice.type === "voice" && voice.quote}<p class="extra"><span class="lbl">{t("ui.moments.voice")}</span> “{voice.quote}”</p>{/if}
            {#if song && song.type === "song"}<p class="extra"><span class="lbl">{t("ui.moments.song")}</span> {song.title}{song.artist ? ` · ${song.artist}` : ""}</p>{/if}
            {#if !readonly || (compact && onopen)}
              <div class="actions">
                {#if !readonly}
                  <button type="button" class="act" aria-pressed={m.state === "starred"} data-action="moment-star" disabled={busy === m.moment_id}
                    aria-label={m.state === "starred" ? t("ui.moments.unstar") : t("ui.moments.star")} title={m.state === "starred" ? t("ui.moments.unstar") : t("ui.moments.star")}
                    onclick={() => set(m, m.state === "starred" ? "auto" : "starred")}>{m.state === "starred" ? "★" : "☆"}</button>
                  <button type="button" class="act text" data-action="moment-discard" disabled={busy === m.moment_id} onclick={() => set(m, "discarded")}>{t("ui.moments.discard")}</button>
                {/if}
                {#if compact && onopen}<button type="button" class="act text open" data-action="moment-open" onclick={() => onopen?.(m.story_date)}>{t("ui.moments.from", { date: shortDate(m.story_date) })}</button>{/if}
              </div>
            {/if}
          </div>
        </article>
      {/each}
    </div>
    {#if undo}
      <p class="status" role="status">{t("ui.moments.discarded")} <button type="button" class="linkish" data-action="moment-undo" onclick={() => { const u = undo; if (u) set(u, "auto"); }}>{t("ui.moments.undo")}</button></p>
    {/if}
    {#if error}<p class="status err" role="alert">{tm(error)}</p>{/if}
  </section>
{/if}

<style>
  .moments { margin: 18px 0 8px; }
  .eyebrow { margin: 0 0 10px; font: 600 12px/1.2 var(--sans); letter-spacing: .06em; text-transform: uppercase; color: var(--ink-2); }
  .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 14px; }
  .card { background: var(--paper); border: 1px solid var(--rule); border-radius: 12px; overflow: hidden; display: flex; flex-direction: column; box-shadow: 0 1px 2px rgba(20, 22, 30, .05); }
  .pics { display: grid; gap: 2px; background: var(--rule); }
  .pics.n1 { grid-template-columns: 1fr; }
  .pics.n1 .pic { aspect-ratio: 16 / 9; }
  .pics.n2 { grid-template-columns: 1fr 1fr; }
  .pics.n3 { grid-template-columns: 2fr 1fr 1fr; }
  .pics.n4 { grid-template-columns: repeat(4, 1fr); }
  /* a size container: the card art sizes itself in container units */
  .pic { overflow: hidden; aspect-ratio: 1; display: grid; place-items: center; background: var(--bg-3); container-type: inline-size; }
  .pic :global(.photo) { width: 100%; height: 100%; aspect-ratio: auto; }
  /* one picture: a square in the middle of a wide frame (cards are drawn for a square) */
  .pics.n1 .pic :global(.photo) { width: 56.25%; height: 100%; aspect-ratio: auto; }
  .body { padding: 12px 14px 12px; display: flex; flex-direction: column; gap: 4px; flex: 1; }
  .meta { display: flex; align-items: center; gap: 8px; font-size: 12px; color: var(--ink-2); }
  .chip { font: 600 11.5px/1 var(--sans); padding: 4px 8px; border-radius: 999px; background: var(--accent-soft); color: var(--ink); }
  .k-funny .chip { background: #fde9c8; color: #5a3b00; }
  .k-best .chip { background: #d8f1e5; color: #0f4d34; }
  .k-late_night .chip { background: #dfe0f6; color: #24275e; }
  .k-starred .chip { background: #fbe3a1; color: #4d3800; }
  .time { font-variant-numeric: tabular-nums; }
  h3 { margin: 4px 0 0; font: 700 17px/1.25 var(--serif, var(--sans)); color: var(--ink); }
  .cap { margin: 0; font-size: 14px; line-height: 1.45; color: var(--ink); }
  .extra { margin: 2px 0 0; font-size: 13px; color: var(--ink-2); }
  .lbl { font-weight: 600; color: var(--ink-2); }
  .actions { display: flex; align-items: center; gap: 6px; margin-top: auto; padding-top: 8px; }
  .act { background: none; border: 1px solid var(--rule); border-radius: 8px; min-width: 32px; min-height: 32px; padding: 0 10px; font-size: 15px; color: var(--ink); cursor: pointer; }
  .act.text { font-size: 13px; color: var(--ink-2); }
  .act[aria-pressed="true"] { color: #b07800; border-color: #e7c35a; }
  .act:hover:not(:disabled) { background: var(--bg-2); color: var(--ink); }
  .act.open { margin-left: auto; border: 0; }
  .status { margin: 8px 0 0; font-size: 13px; color: var(--ink-2); }
  .status.err { color: var(--a-3); }
  .linkish { background: none; border: 0; padding: 0; color: var(--rail); cursor: pointer; text-decoration: underline; font: inherit; }
  .compact .grid { grid-template-columns: repeat(auto-fill, minmax(200px, 1fr)); }
  .compact h3 { font-size: 15.5px; }
  @media (prefers-color-scheme: dark) {
    :global(:root:not([data-theme="light"])) .k-funny .chip { background: #4a3810; color: #fde9c8; }
    :global(:root:not([data-theme="light"])) .k-best .chip { background: #133f2c; color: #d8f1e5; }
    :global(:root:not([data-theme="light"])) .k-late_night .chip { background: #282b5c; color: #dfe0f6; }
    :global(:root:not([data-theme="light"])) .k-starred .chip { background: #4d3a06; color: #fbe3a1; }
  }
  :global(:root[data-theme="dark"]) .k-funny .chip { background: #4a3810; color: #fde9c8; }
  :global(:root[data-theme="dark"]) .k-best .chip { background: #133f2c; color: #d8f1e5; }
  :global(:root[data-theme="dark"]) .k-late_night .chip { background: #282b5c; color: #dfe0f6; }
  :global(:root[data-theme="dark"]) .k-starred .chip { background: #4d3a06; color: #fbe3a1; }
  @media (max-width: 560px) { .grid { grid-template-columns: 1fr; } }
</style>
