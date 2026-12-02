<script lang="ts">
  // 0.9 Notes: every voice and text note of the last 60 story days, newest day first,
  // each with its episode; "Record a note" opens today's note page.
  import { onMount } from "svelte";
  import Icon from "./Icon.svelte";
  import TranscriptPlayer from "./TranscriptPlayer.svelte";
  import { notesListDays } from "./api";
  import { mmss } from "./audio";
  import { t } from "./i18n.svelte";
  import { shortDate } from "./text";
  import type { IndexEntry, Note } from "./types";

  let { index, onopen, onrecord }: { index: IndexEntry[]; onopen: (date: string) => void; onrecord: () => void } = $props();
  let notes: Note[] = $state([]);
  let loading = $state(true);
  let error = $state("");
  let listening: Record<string, boolean> = $state({});

  onMount(async () => {
    try {
      notes = (await notesListDays(60)).notes;
    } catch (e) {
      error = String(e);
    } finally {
      loading = false;
    }
  });

  const days = $derived.by(() => {
    const m = new Map<string, Note[]>();
    for (const n of notes) m.set(n.story_date, [...(m.get(n.story_date) ?? []), n]);
    return [...m.entries()].sort((a, b) => b[0].localeCompare(a[0]));
  });
  const titleOf = (d: string) => index.find((e) => e.story_date === d);
</script>

<section class="col page gutter" aria-label={t("ui.nav.notes")} data-testid="notes-page">
  <h1 class="page-title">{t("ui.nav.notes")}</h1>
  <p class="lede">{t("ui.notespage.lede")}</p>
  <button type="button" class="btn primary" data-action="notes-record" onclick={onrecord}><Icon name="mic" size="xs" />{t("ui.app.record")}</button>
  {#if error}<p class="notice err" role="alert">{error}</p>{/if}
  {#if loading}
    <p class="empty" role="status">{t("ui.common.loading")}</p>
  {:else if !days.length}
    <p class="empty">{t("ui.notespage.empty")}</p>
  {/if}
  {#each days as [date, list] (date)}
    {@const ep = titleOf(date)}
    <div class="day">
      <div class="dh">
        <b>{shortDate(date)}</b>
        {#if ep}<button type="button" class="linkish" onclick={() => onopen(date)}>{t("ui.lookback.episode", { n: ep.episode_no })} · {ep.title}</button>{/if}
      </div>
      {#each list as n (n.note_id)}
        <div class="n" data-testid="notes-item" data-kind={n.kind}>
          <span class="meta">{n.time} · {n.kind === "voice" ? `${t("ui.notes.voice_note")}${n.duration_sec ? ` · ${mmss(n.duration_sec)}` : ""}` : t("ui.notes.text_note")}{n.mood ? ` · ${t(`ui.notes.mood.${n.mood}`)}` : ""}</span>
          {#if !(n.audio && listening[n.note_id])}<p>{n.text ?? t("ui.notes.not_transcribed")}</p>{/if}
          {#if n.audio}<TranscriptPlayer date={n.story_date} note={n} onopened={() => (listening[n.note_id] = true)} onerror={(e) => (error = e)} />{/if}
        </div>
      {/each}
    </div>
  {/each}
</section>

<style>
  .day { border-top: 1px solid var(--rule); padding: 18px 0; margin-top: 18px; }
  .dh { display: flex; gap: 12px; align-items: baseline; flex-wrap: wrap; font-size: 14px; }
  .n { margin-top: 12px; }
  .meta { font-size: 12.5px; color: var(--ink-3); }
  .n p { margin: 4px 0 0; font-family: var(--serif); font-size: 18px; line-height: 1.6; }
</style>
