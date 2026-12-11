<script lang="ts">
  import { onMount, untrack } from "svelte";
  import Commentary from "./Commentary.svelte";
  import Moments from "./Moments.svelte";
  import Reel from "./Reel.svelte";
  import DayStrip from "./DayStrip.svelte";
  import Icon from "./Icon.svelte";
  import Lightbox from "./Lightbox.svelte";
  import MyPhotosPanel from "./MyPhotosPanel.svelte";
  import Polaroid from "./Polaroid.svelte";
  import PosterPanel from "./PosterPanel.svelte";
  import { MAX_BYTES, fileBase64, photoKey, pictureFiles, toPhoto } from "./photos";
  import Soundtrack from "./Soundtrack.svelte";
  import BossCard from "./BossCard.svelte";
  import TodoYesterday from "./TodoYesterday.svelte";
  import BetYesterday from "./BetYesterday.svelte";
  import BetSide from "./BetSide.svelte";
  import Rating from "./Rating.svelte";
  import type { FeedbackSource } from "./bets";
  import { readMinutes, storytellerMark } from "./feed";
  import { i18n, msg, t, tl, tm, type Msg } from "./i18n.svelte";
  import { castIcon, nameIcon } from "./icons.svelte";
  import { markPieces, roleLabel, shortDate } from "./text";
  import { BUILTIN_VOICES, type Episode, type IndexEntry, type Moment, type MyPhotos, type NotesSource, type Photo, type Soul, type Voice } from "./types";

  let {
    episode,
    busyVoice = null,
    busyDeeper = false,
    error = null,
    onvoice,
    voices = true,
    prev = null,
    next = null,
    onnav,
    onphotoremoved,
    souls = [],
    oncast,
    onrecord,
    ownPhotos = false,
    readMine,
    notes,
    feedback,
  }: {
    episode: Episode;
    busyVoice?: Voice | null;
    /** 0.18: the running rewrite is the longer cut (changes the progress line) */
    busyDeeper?: boolean;
    error?: string | null;
    onvoice?: (v: Voice, depth?: "standard" | "deep") => void;
    voices?: boolean;
    prev?: IndexEntry | null;
    next?: IndexEntry | null;
    onnav?: (date: string) => void;
    onphotoremoved?: () => void;
    /** the owner's storytellers (custom souls are offered next to the built-ins) */
    souls?: Soul[];
    /** 0.9: a cast tag opens that cast member's episodes */
    oncast?: (castId: string) => void;
    /** 0.9: the action bar's "Record a note" (scrolls to the commentary) */
    onrecord?: boolean;
    /** 0.13: the owner's own pictures (add, caption, move, remove; Game Bar suggestions). The PC app only. */
    ownPhotos?: boolean;
    /** 0.16.1 (phone): the owner's pictures to show, read-only, from the PC */
    readMine?: (date: string) => Promise<MyPhotos>;
    /** 0.21.1 (phone): the day's notes (text, words, audio) read from the PC, read-only */
    notes?: NotesSource;
    /** F2/I1 (phone): bets and the rating through the phone's queue. The PC app reads the pipeline itself. */
    feedback?: FeedbackSource;
  } = $props();

  // Text that belongs to the story follows the episode's language; buttons follow the app.
  const S = $derived(tl(episode.language ?? "en"));

  // the day's moments ("Moment of the day", moments.py); star/discard on the PC only
  let moments: Moment[] = $state(untrack(() => episode.moments ?? []));
  $effect(() => { moments = episode.moments ?? []; });

  // M6: stars (proud moments) and "On this day"
  let stars: { episode: boolean; acts: string[] } = $state({ episode: false, acts: [] });
  let earlier: { date: string; title: string; years_ago?: number }[] = $state([]);
  // the phone has no pipeline CLI: stars and "On this day" are PC-only, so it neither asks nor shows them
  onMount(() => {
    if (readMine) return;
    import("./api").then(async ({ onThisDay }) => {
      try {
        const r = await onThisDay(episode.story_date);
        stars = r.stars;
        earlier = r.episodes;
      } catch { /* the episode works without it */ }
    });
  });
  async function toggleStar(beat: string | null) {
    const { setStar } = await import("./api");
    const on = beat ? !stars.acts.includes(beat) : !stars.episode;
    const r = await setStar(episode.story_date, beat, on);
    if (r.moments) moments = r.moments; // a starred act is also a moment
    stars = beat
      ? { ...stars, acts: on ? [...stars.acts, beat] : stars.acts.filter((b) => b !== beat) }
      : { ...stars, episode: on };
  }

  async function removePhoto(shotId: string) {
    const { photoRemove } = await import("./api");
    await photoRemove(episode.story_date, shotId);
    onphotoremoved?.();
  }

  const VOICES = $derived.by(() => {
    const list: { id: Voice; label: string; custom: boolean }[] = BUILTIN_VOICES.map((v) => ({ id: v, label: t(`ui.voices.${v}`), custom: false }));
    for (const s of souls) if (!s.builtin && !s.errors?.name) list.push({ id: s.slug, label: s.name, custom: true });
    if (!list.some((v) => v.id === episode.voice)) list.push({ id: episode.voice, label: episode.soul?.name ?? episode.voice, custom: true });
    return list;
  });
  const narrator = $derived(episode.soul?.name ?? ((BUILTIN_VOICES as readonly string[]).includes(episode.voice) ? S(`ui.voices.${episode.voice}`) : episode.voice));
  const mark = $derived(storytellerMark(episode.voice, episode.soul?.name));
  const castTags = $derived(episode.cast.filter((c) => c.role !== "hero").slice(0, 4));
  const minutes = $derived(
    readMinutes([
      episode.hook, episode.previously_on, ...episode.acts.flatMap((a) => a.paragraphs), episode.next_time.body,
      ...(episode.lenses ?? []).flatMap((l) => [...l.paragraphs, l.guess ?? ""]),
      ...(episode.in_your_words ?? []).flatMap((w) => [w.quote, w.reply]), episode.question ?? "",
    ]),
  );
  const deep = $derived(episode.depth === "deep");
  function toNotes() {
    document.querySelector('[data-testid="commentary"]')?.scrollIntoView({ block: "start", behavior: "smooth" });
  }
  const busyLabel = $derived(VOICES.find((v) => v.id === busyVoice)?.label ?? busyVoice ?? "");
  const beatTime = $derived(new Map(episode.beats.map((b) => [b.beat_id, b.start])));
  const hookParas = $derived(episode.hook.split(/\n+/).filter(Boolean));
  const photosByBeat = $derived.by(() => {
    const m = new Map<string, Photo[]>();
    for (const p of episode.photos ?? []) m.set(p.beat_id, [...(m.get(p.beat_id) ?? []), p]);
    return m;
  });
  const TILTS = [-2, 2.5, -1.5, 2];
  // 0.15 music: the songs that played during each act (longest first, two at most)
  const songsByBeat = $derived.by(() => {
    const m = new Map<string, { title: string; artist: string | null }[]>();
    for (const tr of [...(episode.soundtrack?.tracks ?? [])].sort((a, b) => b.minutes - a.minutes)) {
      if (!tr.beat_id) continue;
      const l = m.get(tr.beat_id) ?? [];
      if (l.length < 2) l.push(tr);
      m.set(tr.beat_id, l);
    }
    return m;
  });

  // 0.13 the owner's own pictures, placed next to their acts
  let mine = $state<MyPhotos | null>(null);
  let photoBusy = $state(false);
  let photoStatus: Msg | string = $state("");
  let photoError: Msg | string = $state("");
  let captioned = $state(false);
  let viewer: number | null = $state(null);
  let dropping = $state(false);
  let dropBeat: string | null = $state(null);
  // lenses, the question, the owner's pictures and the soundtrack sit in a side panel; its labels
  // follow the app's language (the lenses' own text and the question follow the story's)
  const hasSide = $derived(!!(episode.lenses?.length || episode.question || episode.soundtrack?.tracks?.length || episode.boss || (ownPhotos && mine)));
  const actBeats = $derived(episode.beats.filter((b) => episode.acts.some((a) => a.beat_id === b.beat_id)));
  const actIds = $derived(new Set(actBeats.map((b) => b.beat_id)));
  const minePhotos = $derived((mine?.photos ?? []).map((p) => toPhoto(p, actBeats)));
  const loosePhotos = $derived(minePhotos.filter((p) => !actIds.has(p.beat_id)));
  const allByBeat = $derived.by(() => {
    const m = new Map(photosByBeat);
    for (const p of minePhotos) if (actIds.has(p.beat_id)) m.set(p.beat_id, [...(m.get(p.beat_id) ?? []), p]);
    return m;
  });
  /** every photo in reading order (the viewer's prev / next) */
  const viewerPhotos = $derived([...episode.acts.flatMap((a) => allByBeat.get(a.beat_id) ?? []), ...loosePhotos]);
  const actChoices = $derived(episode.acts.map((a) => ({ beat_id: a.beat_id, label: `${beatTime.get(a.beat_id) ?? ""} · ${a.heading}` })));
  const openPhoto = (p: Photo) => { const i = viewerPhotos.findIndex((x) => photoKey(x) === photoKey(p)); if (i >= 0) viewer = i; };
  const errText = (key?: string): Msg | string => (key && key.startsWith("ui.") ? msg(key) : key || msg("ui.photos.err_not_picture"));

  async function loadMine() {
    if (!ownPhotos && !readMine) return;
    try {
      if (readMine) { mine = await readMine(episode.story_date); return; }
      const { myPhotos } = await import("./api");
      mine = await myPhotos(episode.story_date);
    } catch { /* the episode works without them */ }
  }
  async function addFiles(files: File[], source: "file" | "drop" | "paste", beat: string | null = null) {
    if (!mine || photoBusy) return;
    const { pictures, other } = pictureFiles(files);
    photoError = other ? msg("ui.photos.err_not_picture") : "";
    if (!pictures.length) return;
    const { photoAdd } = await import("./api");
    photoBusy = true;
    let added = 0;
    try {
      for (const [i, f] of pictures.entries()) {
        if (mine.photos.length + added >= mine.max) { photoError = msg("ui.photos.err_full"); break; }
        if (f.size > MAX_BYTES) { photoError = msg("ui.photos.err_too_big"); continue; }
        photoStatus = msg("ui.photos.adding", { n: i + 1, total: pictures.length });
        const r = await photoAdd(episode.story_date, await fileBase64(f), source, f.lastModified, beat);
        if (r.ok) added++;
        else photoError = errText(r.error);
      }
    } catch (e) {
      photoError = String(e);
    } finally {
      photoBusy = false;
      photoStatus = added ? msg("ui.photos.added", { count: added }) : "";
      await loadMine();
    }
  }
  async function photoCall(fn: () => Promise<{ ok: boolean; error?: string }>) {
    photoBusy = true;
    photoError = "";
    photoStatus = "";
    try {
      const r = await fn();
      if (!r.ok) photoError = errText(r.error);
    } catch (e) {
      photoError = String(e);
    } finally {
      photoBusy = false;
      await loadMine();
    }
  }
  const api = () => import("./api");
  const addSuggestion = (name: string) => photoCall(async () => (await api()).photoAddGamebar(episode.story_date, name));
  const dismissSuggestion = (name: string) => photoCall(async () => (await api()).photoDismiss(episode.story_date, name));
  const moveMine = (id: string, beat: string | null) => photoCall(async () => (await api()).photoMove(episode.story_date, id, beat));
  const deleteMine = (id: string) => photoCall(async () => (await api()).photoDelete(episode.story_date, id));
  async function captionMine(id: string, text: string) {
    await photoCall(async () => (await api()).photoCaption(episode.story_date, id, text));
    if (!photoError) { captioned = true; photoStatus = msg("ui.photos.caption_saved"); }
  }

  // drop pictures anywhere on the episode (onto an act: next to that act); drag an own picture to another act
  const hasFiles = (e: DragEvent) => [...(e.dataTransfer?.types ?? [])].includes("Files");
  const isPhotoDrag = (e: DragEvent) => [...(e.dataTransfer?.types ?? [])].includes("application/x-pipestory-photo");
  const chapterOf = (e: DragEvent) => (e.target as HTMLElement | null)?.closest?.<HTMLElement>(".chapter")?.dataset.beat ?? null;
  function dragOver(e: DragEvent) {
    if (!mine || !(hasFiles(e) || isPhotoDrag(e))) return;
    e.preventDefault();
    if (e.dataTransfer) e.dataTransfer.dropEffect = isPhotoDrag(e) ? "move" : "copy";
    dropping = hasFiles(e);
    dropBeat = chapterOf(e);
  }
  function dragLeave(e: DragEvent) {
    if (!(e.relatedTarget instanceof Node) || !(e.currentTarget as Node).contains(e.relatedTarget)) { dropping = false; dropBeat = null; }
  }
  function drop(e: DragEvent) {
    if (!mine || !(hasFiles(e) || isPhotoDrag(e))) return;
    e.preventDefault();
    const beat = chapterOf(e);
    dropping = false;
    dropBeat = null;
    const id = e.dataTransfer?.getData("application/x-pipestory-photo");
    if (id) { if (beat) moveMine(id, beat); return; }
    addFiles([...(e.dataTransfer?.files ?? [])], "drop", beat);
  }

  let story: HTMLElement | undefined = $state();
  let fill: HTMLElement | undefined = $state();
  let armed = $state(false);

  // Motion: rail fill and act dots light up while reading. With reduced motion
  // (or no IntersectionObserver) everything is shown as already read.
  onMount(() => {
    const reduce = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? true;
    const chapters = () => story?.querySelectorAll<HTMLElement>(".chapter") ?? [];
    if (reduce || !("IntersectionObserver" in window)) {
      chapters().forEach((c) => c.classList.add("seen"));
      return;
    }
    armed = true;
    const io = new IntersectionObserver(
      (es) => es.forEach((e) => { if (e.isIntersecting) { e.target.classList.add("seen"); io.unobserve(e.target); } }),
      { rootMargin: "0px 0px -25% 0px" },
    );
    chapters().forEach((c) => io.observe(c));
    const onScroll = () => {
      if (!story || !fill) return;
      const r = story.getBoundingClientRect();
      const p = (innerHeight * 0.6 - r.top) / r.height;
      fill.style.transform = `scaleY(${Math.max(0, Math.min(1, p))})`;
      // a jump (End key, scrollbar) skips acts the observer never sees: everything
      // above the reading line counts as read
      chapters().forEach((c) => {
        if (!c.classList.contains("seen") && c.getBoundingClientRect().top < innerHeight * 0.75) {
          c.classList.add("seen");
          io.unobserve(c);
        }
      });
    };
    addEventListener("scroll", onScroll, { passive: true });
    onScroll();
    return () => { io.disconnect(); removeEventListener("scroll", onScroll); };
  });

  onMount(() => { if (!ownPhotos && readMine) loadMine(); });
  // 0.13: the owner's pictures; the Game Bar folder is looked at again whenever the window gets focus
  onMount(() => {
    if (!ownPhotos) return;
    loadMine();
    const onFocus = () => { if (!photoBusy) loadMine(); };
    const onPaste = (e: ClipboardEvent) => {
      const el = e.target as HTMLElement | null;
      if (el?.closest?.("input, textarea, [contenteditable]") || viewer !== null) return;
      const files = [...(e.clipboardData?.files ?? [])];
      if (!files.length) return;
      e.preventDefault();
      addFiles(files, "paste");
    };
    addEventListener("focus", onFocus);
    document.addEventListener("paste", onPaste);
    return () => { removeEventListener("focus", onFocus); document.removeEventListener("paste", onPaste); };
  });
</script>

<!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
{#snippet polaroid(ph: Photo, k: number)}
  <Polaroid photo={ph} tilt={TILTS[k % TILTS.length]} date={episode.story_date} onremove={removePhoto} onopen={() => openPhoto(ph)}
    acts={actChoices} oncaption={ownPhotos && ph.kind === "mine" ? captionMine : undefined} onmove={ownPhotos && ph.kind === "mine" ? moveMine : undefined}
    ondelete={ownPhotos && ph.kind === "mine" ? deleteMine : undefined} />
{/snippet}

<article class="col ep" class:armed class:dropping data-testid="episode" lang={episode.language ?? "en"} ondragover={dragOver} ondragleave={dragLeave} ondrop={drop}>
  <div class="ep-main">
    <header class="hero">
      <PosterPanel {episode} canSave={!readMine} />
      {#if castTags.length}
        <div class="tags">{#each castTags as c (c.cast_id)}<button type="button" class="chip" onclick={() => oncast?.(c.cast_id)}>{c.name}</button>{/each}{#if episode.quiet_day}<span class="chip quiet">{S("ui.episode.quiet_day")}</span>{/if}</div>
      {/if}
      <div class="eyebrow"><b>{S("story.md.episode", { n: episode.episode_no })}</b> · {episode.date_label}{episode.quiet_day ? ` · ${S("ui.episode.quiet_day")}` : ""}</div>
      {#if earlier.length}
        <p class="onthisday" data-testid="onthisday">{t("ui.episode.on_this_day")}
          {#each earlier as e, i (e.date)}{i ? ", " : ""}<button type="button" class="linkish" onclick={() => onnav?.(e.date)}>{t("ui.episode.years_ago", { count: e.years_ago ?? 1 })}, “{e.title}”</button>{/each}
        </p>
      {/if}
      <h1>{episode.title}</h1>
      <p class="dek">{episode.dek}</p>
      <div class="byline">
        <div class="avatar {mark.cls}" aria-hidden="true">{mark.letters}</div>
        <div data-testid="byline"><b>{episode.soul ? S("ui.episode.told_by", { name: episode.soul.name }) : S("ui.episode.narrated", { voice: narrator })}</b><br />{t("ui.episode.read_time", { count: minutes })} · {episode.validation_status === "template" || !episode.model || episode.model === "template" ? S("ui.episode.by_template") : S("ui.episode.by_model", { model: episode.model })}</div>
      </div>
      {#if voices}
        <div class="persona" role="group" aria-label={t("ui.episode.voice_group")}>
          <span class="lbl" aria-hidden="true">{t("ui.episode.voice_group")}</span>
          {#each VOICES as v (v.id)}
            <button
              type="button"
              class="pill"
              class:custom={v.custom}
              data-voice={v.id}
              aria-pressed={episode.voice === v.id}
              disabled={busyVoice !== null}
              onclick={() => episode.voice !== v.id && onvoice?.(v.id)}>{v.label}</button>
          {/each}
        </div>
      {/if}
      <div class="actionbar">
        {#if !readMine}<button type="button" class="star" aria-pressed={stars.episode} data-testid="star-episode" onclick={() => toggleStar(null)}
          aria-label={stars.episode ? t("ui.episode.unstar") : t("ui.episode.star_label")}>{stars.episode ? `★ ${t("ui.episode.proud")}` : `☆ ${t("ui.episode.star")}`}</button>{/if}
        <button type="button" class="a" data-action="to-notes" onclick={toNotes}><Icon name="comment" size="sm" />{t("ui.episode.notes_link")}</button>
        <span class="gap"></span>
        {#if onvoice && voices && episode.can_go_deeper !== false && !episode.quiet_day}
          <button type="button" class="a" data-action="go-deeper" disabled={busyVoice !== null} title={deep ? t("ui.episode.shorter_hint") : t("ui.episode.deeper_hint")}
            onclick={() => onvoice?.(episode.voice, deep ? "standard" : "deep")}><Icon name={deep ? "minus" : "plus"} size="sm" />{deep ? t("ui.episode.shorter") : t("ui.episode.deeper")}</button>
        {/if}
        {#if onrecord}<button type="button" class="a" data-action="record-note" onclick={toNotes}><Icon name="mic" size="sm" />{t("ui.app.record")}</button>{/if}
      </div>
      {#if busyVoice}
        <p class="notice" role="status">{busyDeeper ? t("ui.episode.deepening", { voice: busyLabel }) : t("ui.episode.rewriting", { voice: busyLabel })}</p>
      {:else if error}
        <p class="notice err" role="alert">{error}</p>
      {:else if episode.validation_status === "template" && episode.fallback_reason}
        <p class="notice">{t("ui.episode.template_notice", { reason: episode.fallback_reason })}</p>
      {/if}
    </header>

    {#key episode.story_date}<Moments {moments} date={episode.story_date} lang={episode.language ?? "en"} readonly={!!readMine} onchange={(m) => (moments = m)} />{/key}
    {#if !readMine}{#key `${episode.story_date}:${moments.map((m) => m.moment_id + m.state).join()}`}<Reel date={episode.story_date} />{/key}{/if}

    <section class="coldopen" aria-label={S("ui.episode.opening")}>
      {#each hookParas as p, i (i)}<p>{p}</p>{/each}
    </section>

    <div class="prev">
      <span class="eyebrow">{S("ui.episode.previously")}</span>
      {episode.previously_on}
    </div>

    {#if episode.cast.length}
      <div class="cast">
        <div class="eyebrow">{S("story.md.starring")}</div>
        <div class="cast-list">
          {#each episode.cast as c (c.cast_id)}
            {@const det = episode.cast_details?.[c.cast_id]}
            {@const ic = castIcon(c.cast_id)}
            <div class="role">
              <span>{roleLabel(c.role, episode.language ?? "en")}</span>
              <b>{#if ic}<img class="ico inl" src={ic} alt="" data-icon />{/if}{c.name}</b>
              {c.line}
              {#if det?.appearances}<small>{S("story.md.appearances", { count: det.appearances })}</small>{/if}
            </div>
          {/each}
        </div>
      </div>
    {/if}

    <div class="strip">
      <div class="stats">
        {#each episode.stats as s (s.label)}<div><b>{s.value}</b>{s.label}</div>{/each}
      </div>
      {#if episode.strip.length}<DayStrip strip={episode.strip} lang={episode.language ?? "en"} />{/if}
      {#if episode.phone_top_apps?.length}
        <div class="receipts phone-apps" aria-label={S("ui.episode.on_phone")}><span class="eyebrow">{S("ui.episode.on_phone")}</span>{#each episode.phone_top_apps as a (a.name)}{@const ic = nameIcon(a.name)}<span class="chip">{#if ic}<img class="ico inl" src={ic} alt="" data-icon />{/if}{a.name} {a.time}</span>{/each}</div>
      {/if}
    </div>

    {#if episode.acts.length}
      <section class="story" aria-label={S("ui.episode.acts")} bind:this={story}>
        <div class="rail" aria-hidden="true"><i bind:this={fill}></i></div>
        {#each episode.acts as act (act.beat_id)}
          <article class="chapter" class:droptarget={dropBeat === act.beat_id} data-beat={act.beat_id}>
            <div class="when">{beatTime.get(act.beat_id) ?? ""}</div>
            <div class="body">
              <div class="kicker">{act.kicker}
                {#if !readMine}<button type="button" class="star" aria-pressed={stars.acts.includes(act.beat_id)} onclick={() => toggleStar(act.beat_id)}
                  aria-label={stars.acts.includes(act.beat_id) ? t("ui.episode.unstar_act", { heading: act.heading }) : t("ui.episode.star_act", { heading: act.heading })}>{stars.acts.includes(act.beat_id) ? "★" : "☆"}</button>{/if}
              </div>
              <h2>{act.heading}</h2>
              {#each act.paragraphs as p, i (i)}
                <p>{#each markPieces(p, act.highlights) as piece, j (j)}{#if piece.mark}<mark>{piece.text}</mark>{:else}{piece.text}{/if}{/each}</p>
              {/each}
              {#if allByBeat.get(act.beat_id)?.length}
                <div class="photos">
                  {#each allByBeat.get(act.beat_id) ?? [] as ph, k (photoKey(ph))}{@render polaroid(ph, k + act.beat_id.length)}{/each}
                </div>
              {/if}
              {#if act.receipts.length}
                <div class="receipts">{#each act.receipts as r (r)}<span class="chip">{r}</span>{/each}</div>
              {/if}
              {#if songsByBeat.get(act.beat_id)?.length}
                <p class="playing" data-testid="act-songs"><Icon name="music" size="xs" /><span>{S("ui.episode.playing")}: {(songsByBeat.get(act.beat_id) ?? []).map((s) => `“${s.title}”${s.artist ? ` · ${s.artist}` : ""}`).join(", ")}</span></p>
              {/if}
            </div>
          </article>
        {/each}
      </section>
    {/if}

    {#if episode.in_your_words?.length}
      <section class="words" aria-label={S("story.md.in_your_words")} data-testid="in-your-words">
        <h3 class="sect">{S("story.md.in_your_words")}</h3>
        {#each episode.in_your_words as w, i (i)}
          <figure class="own" data-source={w.source}>
            <blockquote>“{w.quote}”</blockquote>
            <figcaption>{w.reply}</figcaption>
          </figure>
        {/each}
      </section>
    {/if}
  </div>

  {#if hasSide}
    <!-- the day's extras, beside the story on wide windows (sticky, scrolls on its own), under the acts on narrow ones -->
    <div class="ep-side" data-testid="episode-side">
      {#if episode.lenses?.length}
        <section class="lenses" aria-label={t("story.md.lenses")} data-testid="lenses">
          <h3 class="sect">{t("story.md.lenses")}</h3>
          {#each episode.lenses as l (l.lens_id)}
            <details class="lens" data-lens={l.lens_id}>
              <summary><span class="kicker">{t(`story.template.lens.labels.${l.lens_id}`)}</span><span class="lh">{l.heading}</span></summary>
              {#each l.paragraphs as p, i (i)}<p>{p}</p>{/each}
              {#if l.guess}<p class="guess" data-testid="lens-guess"><b>{t("story.md.guess")}:</b> {l.guess}</p>{/if}
              {#if l.receipts?.length}<div class="receipts">{#each l.receipts as r (r)}<span class="chip">{r}</span>{/each}</div>{/if}
            </details>
          {/each}
        </section>
      {/if}

      {#if episode.question}
        <aside class="question" aria-label={t("story.md.question")} data-testid="question">
          <div class="eyebrow">{t("story.md.question")}</div>
          <p>{episode.question}</p>
        </aside>
      {/if}

      {#if episode.boss}<BossCard boss={episode.boss} />{/if}

      {#if episode.soundtrack?.tracks?.length}<Soundtrack soundtrack={episode.soundtrack} lang={i18n.lang} />{/if}

      {#if ownPhotos && mine}
        <MyPhotosPanel data={mine} busy={photoBusy} status={tm(photoStatus)} error={tm(photoError)} {captioned}
          onfiles={(f) => addFiles(f, "file")} onsuggest={addSuggestion} ondismiss={dismissSuggestion}
          onrewrite={onvoice && voices ? () => { captioned = false; onvoice?.(episode.voice); } : undefined}>
          {#snippet loose()}
            {#if loosePhotos.length}<div class="photos">{#each loosePhotos as ph, k (photoKey(ph))}{@render polaroid(ph, k)}{/each}</div>{/if}
          {/snippet}
        </MyPhotosPanel>
      {/if}

    </div>
  {/if}

  <div class="ep-rest">
    {#if dropping}<div class="dropnote" aria-hidden="true">{t("ui.photos.drop_here")}</div>{/if}
    {#if viewer !== null && viewerPhotos.length}
      <Lightbox photos={viewerPhotos} bind:index={viewer} date={episode.story_date} onclose={() => (viewer = null)} />
    {/if}

    <Commentary date={episode.story_date} storyLang={episode.language ?? "en"} source={notes} />
    {#if !notes}<TodoYesterday date={episode.story_date} storyLang={episode.language ?? "en"} />{/if}
    {#if !notes || feedback}<BetYesterday date={episode.story_date} source={feedback} />{/if}

    <aside class="next" aria-label={S("ui.episode.next_label")}>
      <div class="eyebrow">{S("story.md.next")}</div>
      <h3>{episode.next_time.heading}</h3>
      <p>{episode.next_time.body}</p>
      <div class="hand">{episode.next_time.prediction}</div>
      {#if !notes || feedback}<BetSide date={episode.story_date} source={feedback} />{/if}
    </aside>

    {#if episode.learned.length}
      <aside class="notes" aria-label={S("story.md.learned")}>
        <h3>{S("story.md.learned")}</h3>
        <ul>{#each episode.learned as l, i (i)}<li>{l}</li>{/each}</ul>
      </aside>
    {/if}

    {#if !notes || feedback}<Rating date={episode.story_date} source={feedback} />{/if}

    {#if prev || next}
      <nav class="epnav" aria-label={t("ui.episode.other_episodes")}>
        {#if prev}
          <button type="button" class="prev" onclick={() => onnav?.(prev.id ?? prev.story_date)}>
            <small>← {t("ui.episode.ep_date", { n: prev.episode_no, date: shortDate(prev.story_date) })}</small><span>{prev.title}</span>
          </button>
        {/if}
        {#if next}
          <button type="button" class="next" onclick={() => onnav?.(next.id ?? next.story_date)}>
            <small>{t("ui.episode.ep_date", { n: next.episode_no, date: shortDate(next.story_date) })} →</small><span>{next.title}</span>
          </button>
        {/if}
      </nav>
    {/if}

    <footer>
      <div>
        {S("story.md.footer", { date: episode.story_date })}{episode.coverage_pct != null ? ` · ${S("story.md.coverage", { pct: episode.coverage_pct })}` : ""} ·
        {S("story.md.secrets", { n: episode.secrets_sent })} · {S("story.md.narrator", { model: episode.model ?? "", status: episode.validation_status })}{episode.soul ? ` · ${S("ui.episode.soul_version", { version: episode.soul.version, hash: episode.soul.hash })}` : ""}
      </div>
      {#if episode.markdown_path}<div>{t("ui.episode.saved_to", { path: episode.markdown_path })}</div>{/if}
    </footer>
  </div>
</article>
