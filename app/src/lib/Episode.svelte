<script lang="ts">
  import { onMount } from "svelte";
  import Commentary from "./Commentary.svelte";
  import DayStrip from "./DayStrip.svelte";
  import Icon from "./Icon.svelte";
  import Polaroid from "./Polaroid.svelte";
  import { readMinutes, storytellerMark } from "./feed";
  import { t, tl } from "./i18n.svelte";
  import { markPieces, roleLabel, shortDate } from "./text";
  import { BUILTIN_VOICES, type Episode, type IndexEntry, type Photo, type Soul, type Voice } from "./types";

  let {
    episode,
    busyVoice = null,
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
  }: {
    episode: Episode;
    busyVoice?: Voice | null;
    error?: string | null;
    onvoice?: (v: Voice) => void;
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
  } = $props();

  // Text that belongs to the story follows the episode's language; buttons follow the app.
  const S = $derived(tl(episode.language ?? "en"));

  // M6: stars (proud moments) and "On this day"
  let stars: { episode: boolean; acts: string[] } = $state({ episode: false, acts: [] });
  let earlier: { date: string; title: string; years_ago?: number }[] = $state([]);
  onMount(() => {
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
    await setStar(episode.story_date, beat, on);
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
  const minutes = $derived(readMinutes([episode.hook, episode.previously_on, ...episode.acts.flatMap((a) => a.paragraphs), episode.next_time.body]));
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
</script>

<article class="col" class:armed data-testid="episode" lang={episode.language ?? "en"}>
  <header class="hero">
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
      <button type="button" class="star" aria-pressed={stars.episode} data-testid="star-episode" onclick={() => toggleStar(null)}
        aria-label={stars.episode ? t("ui.episode.unstar") : t("ui.episode.star_label")}>{stars.episode ? `★ ${t("ui.episode.proud")}` : `☆ ${t("ui.episode.star")}`}</button>
      <button type="button" class="a" data-action="to-notes" onclick={toNotes}><Icon name="comment" size="sm" />{t("ui.episode.notes_link")}</button>
      <span class="gap"></span>
      {#if onrecord}<button type="button" class="a" data-action="record-note" onclick={toNotes}><Icon name="mic" size="sm" />{t("ui.app.record")}</button>{/if}
    </div>
    {#if busyVoice}
      <p class="notice" role="status">{t("ui.episode.rewriting", { voice: busyLabel })}</p>
    {:else if error}
      <p class="notice err" role="alert">{error}</p>
    {:else if episode.validation_status === "template" && episode.fallback_reason}
      <p class="notice">{t("ui.episode.template_notice", { reason: episode.fallback_reason })}</p>
    {/if}
  </header>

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
          <div class="role">
            <span>{roleLabel(c.role, episode.language ?? "en")}</span>
            <b>{c.name}</b>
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
      <div class="receipts phone-apps" aria-label={S("ui.episode.on_phone")}><span class="eyebrow">{S("ui.episode.on_phone")}</span>{#each episode.phone_top_apps as a (a.name)}<span class="chip">{a.name} {a.time}</span>{/each}</div>
    {/if}
  </div>

  {#if episode.acts.length}
    <section class="story" aria-label={S("ui.episode.acts")} bind:this={story}>
      <div class="rail" aria-hidden="true"><i bind:this={fill}></i></div>
      {#each episode.acts as act (act.beat_id)}
        <article class="chapter">
          <div class="when">{beatTime.get(act.beat_id) ?? ""}</div>
          <div class="body">
            <div class="kicker">{act.kicker}
              <button type="button" class="star" aria-pressed={stars.acts.includes(act.beat_id)} onclick={() => toggleStar(act.beat_id)}
                aria-label={stars.acts.includes(act.beat_id) ? t("ui.episode.unstar_act", { heading: act.heading }) : t("ui.episode.star_act", { heading: act.heading })}>{stars.acts.includes(act.beat_id) ? "★" : "☆"}</button>
            </div>
            <h2>{act.heading}</h2>
            {#each act.paragraphs as p, i (i)}
              <p>{#each markPieces(p, act.highlights) as piece, j (j)}{#if piece.mark}<mark>{piece.text}</mark>{:else}{piece.text}{/if}{/each}</p>
            {/each}
            {#if photosByBeat.get(act.beat_id)?.length}
              <div class="photos">
                {#each photosByBeat.get(act.beat_id) ?? [] as ph, k (k)}<Polaroid photo={ph} tilt={TILTS[(k + act.beat_id.length) % TILTS.length]} date={episode.story_date} onremove={removePhoto} />{/each}
              </div>
            {/if}
            {#if act.receipts.length}
              <div class="receipts">{#each act.receipts as r (r)}<span class="chip">{r}</span>{/each}</div>
            {/if}
          </div>
        </article>
      {/each}
    </section>
  {/if}

  <Commentary date={episode.story_date} storyLang={episode.language ?? "en"} />

  <aside class="next" aria-label={S("ui.episode.next_label")}>
    <div class="eyebrow">{S("story.md.next")}</div>
    <h3>{episode.next_time.heading}</h3>
    <p>{episode.next_time.body}</p>
    <div class="hand">{episode.next_time.prediction}</div>
  </aside>

  {#if episode.learned.length}
    <aside class="notes" aria-label={S("story.md.learned")}>
      <h3>{S("story.md.learned")}</h3>
      <ul>{#each episode.learned as l, i (i)}<li>{l}</li>{/each}</ul>
    </aside>
  {/if}

  {#if prev || next}
    <nav class="epnav" aria-label={t("ui.episode.other_episodes")}>
      {#if prev}
        <button type="button" class="prev" onclick={() => onnav?.(prev.story_date)}>
          <small>← {t("ui.episode.ep_date", { n: prev.episode_no, date: shortDate(prev.story_date) })}</small><span>{prev.title}</span>
        </button>
      {/if}
      {#if next}
        <button type="button" class="next" onclick={() => onnav?.(next.story_date)}>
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
</article>
