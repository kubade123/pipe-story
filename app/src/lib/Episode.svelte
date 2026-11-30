<script lang="ts">
  import { onMount } from "svelte";
  import Commentary from "./Commentary.svelte";
  import DayStrip from "./DayStrip.svelte";
  import Polaroid from "./Polaroid.svelte";
  import { markPieces, ROLE_LABEL, shortDate } from "./text";
  import type { Episode, IndexEntry, Photo, Voice } from "./types";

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
  } = $props();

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

  const VOICES: { id: Voice; label: string }[] = [
    { id: "roast", label: "Roast" },
    { id: "coach", label: "Coach" },
    { id: "noir", label: "Noir" },
  ];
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

<article class="col" class:armed data-testid="episode">
  <header class="hero">
    <div class="eyebrow"><b>Episode {episode.episode_no}</b> · {episode.date_label}{episode.quiet_day ? " · Quiet day" : ""}
      <button type="button" class="star" aria-pressed={stars.episode} data-testid="star-episode" onclick={() => toggleStar(null)}
        aria-label={stars.episode ? "Unstar this episode" : "Star this episode"}>{stars.episode ? "★ Proud of this one" : "☆ Star"}</button>
    </div>
    {#if earlier.length}
      <p class="onthisday" data-testid="onthisday">On this day:
        {#each earlier as e, i (e.date)}{i ? ", " : ""}<button type="button" class="linkish" onclick={() => onnav?.(e.date)}>{e.years_ago === 1 ? "a year ago" : `${e.years_ago} years ago`}, “{e.title}”</button>{/each}
      </p>
    {/if}
    <h1>{episode.title}</h1>
    <p class="dek">{episode.dek}</p>
    <div class="byline">
      <div class="avatar" aria-hidden="true">P</div>
      <div>Narrated by PipeStory<br />{episode.validation_status === "template" || !episode.model || episode.model === "template" ? "Written by the PipeStory template" : `Written by ${episode.model}`}</div>
      {#if voices}
      <div class="persona" role="group" aria-label="Narrator voice">
        {#each VOICES as v (v.id)}
          <button
            type="button"
            class="pill"
            aria-pressed={episode.voice === v.id}
            disabled={busyVoice !== null}
            onclick={() => episode.voice !== v.id && onvoice?.(v.id)}>{v.label}</button>
        {/each}
      </div>
      {/if}
    </div>
    {#if busyVoice}
      <p class="notice" role="status">Rewriting this episode in the {busyVoice} voice… with a local model this can take a minute or two.</p>
    {:else if error}
      <p class="notice err" role="alert">{error}</p>
    {:else if episode.validation_status === "template" && episode.fallback_reason}
      <p class="notice">Template episode: {episode.fallback_reason}</p>
    {/if}
  </header>

  <section class="coldopen" aria-label="Opening">
    {#each hookParas as p, i (i)}<p>{p}</p>{/each}
  </section>

  <div class="prev">
    <span class="eyebrow">Previously on PipeStory</span>
    {episode.previously_on}
  </div>

  {#if episode.cast.length}
    <div class="cast">
      <div class="eyebrow">Starring</div>
      <div class="cast-list">
        {#each episode.cast as c (c.cast_id)}
          {@const det = episode.cast_details?.[c.cast_id]}
          <div class="role">
            <span>{ROLE_LABEL[c.role] ?? c.role}</span>
            <b>{c.name}</b>
            {c.line}
            {#if det?.appearances}<small>{det.appearances} {det.appearances === 1 ? "episode" : "episodes"}</small>{/if}
          </div>
        {/each}
      </div>
    </div>
  {/if}

  <div class="strip">
    <div class="stats">
      {#each episode.stats as s (s.label)}<div><b>{s.value}</b>{s.label}</div>{/each}
    </div>
    {#if episode.strip.length}<DayStrip strip={episode.strip} />{/if}
    {#if episode.phone_top_apps?.length}
      <div class="receipts phone-apps" aria-label="On the phone"><span class="eyebrow">On the phone</span>{#each episode.phone_top_apps as a (a.name)}<span class="chip">{a.name} {a.time}</span>{/each}</div>
    {/if}
  </div>

  {#if episode.acts.length}
    <section class="story" aria-label="The day, act by act" bind:this={story}>
      <div class="rail" aria-hidden="true"><i bind:this={fill}></i></div>
      {#each episode.acts as act (act.beat_id)}
        <article class="chapter">
          <div class="when">{beatTime.get(act.beat_id) ?? ""}</div>
          <div class="body">
            <div class="kicker">{act.kicker}
              <button type="button" class="star" aria-pressed={stars.acts.includes(act.beat_id)} onclick={() => toggleStar(act.beat_id)}
                aria-label={stars.acts.includes(act.beat_id) ? `Unstar ${act.heading}` : `Star ${act.heading}`}>{stars.acts.includes(act.beat_id) ? "★" : "☆"}</button>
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

  <Commentary date={episode.story_date} />

  <aside class="next" aria-label="Next episode">
    <div class="eyebrow">Next time, on PipeStory</div>
    <h3>{episode.next_time.heading}</h3>
    <p>{episode.next_time.body}</p>
    <div class="hand">{episode.next_time.prediction}</div>
  </aside>

  {#if episode.learned.length}
    <aside class="notes" aria-label="What I've learned about you">
      <h3>What I've learned about you</h3>
      <ul>{#each episode.learned as l, i (i)}<li>{l}</li>{/each}</ul>
    </aside>
  {/if}

  {#if prev || next}
    <nav class="epnav" aria-label="Other episodes">
      {#if prev}
        <button type="button" class="prev" onclick={() => onnav?.(prev.story_date)}>
          <small>← Episode {prev.episode_no} · {shortDate(prev.story_date)}</small><span>{prev.title}</span>
        </button>
      {/if}
      {#if next}
        <button type="button" class="next" onclick={() => onnav?.(next.story_date)}>
          <small>Episode {next.episode_no} · {shortDate(next.story_date)} →</small><span>{next.title}</span>
        </button>
      {/if}
    </nav>
  {/if}

  <footer>
    <div>
      Built from gold_daily_metrics for {episode.story_date}{episode.coverage_pct != null ? ` · coverage ${episode.coverage_pct}%` : ""} ·
      {episode.secrets_sent} secrets sent · narrator {episode.validation_status}
    </div>
    <div>Saved to {episode.markdown_path}</div>
  </footer>
</article>
