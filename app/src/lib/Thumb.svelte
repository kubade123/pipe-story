<script lang="ts">
  // A feed row's thumbnail: the day's chosen screenshot, else its snapshot card drawn
  // small. Text scales with the box (container units) so it is never cut off, on the
  // phone either. Decorative: the row's title says what the day was.
  import { onMount } from "svelte";
  import { readShot } from "./api";
  import Poster from "./Poster.svelte";
  import { asGenre } from "./poster";
  import type { IndexPhoto, Poster as PosterData } from "./types";

  // 0.24: an episode with a genre shows its poster card (title, genre, the day's screenshot blurred behind)
  let { photo, date, shots = true, poster = null, title = "", no = 0, lang = "en" }: {
    photo: IndexPhoto | null | undefined; date: string; shots?: boolean;
    poster?: PosterData | null; title?: string; no?: number; lang?: string;
  } = $props();
  let src: string | null = $state(null);

  onMount(() => {
    if (shots && photo?.kind === "shot" && photo.image) readShot(date, photo.image).then((u) => (src = u)).catch(() => null);
  });
  const kind = $derived(photo?.kind === "shot" && !src ? "focus" : (photo?.kind ?? "none"));
  const big = $derived(photo?.kind === "shot" ? (photo.caption ?? "") : (photo?.big ?? ""));
  const sub = $derived(photo?.kind === "shot" ? "" : (photo?.lines ?? []).slice(0, 2).map((l) => l.label).join(" · "));
</script>

<div class="thumb k-{kind}" aria-hidden="true" data-testid="thumb">
  {#if asGenre(poster?.genre)}
    <Poster {poster} {title} episodeNo={no} {src} {lang} variant="thumb" uid="t-{date}-{no}" />
  {:else if src}
    <img {src} alt="" />
  {:else if photo}
    <div class="tc">
      <span class="big" class:long={big.length > 8}>{big}</span>
      {#if sub}<span class="cap">{sub}</span>{/if}
    </div>
  {:else}
    <div class="tc"><span class="big">·</span></div>
  {/if}
</div>

<style>
  .thumb { width: 160px; aspect-ratio: 3 / 2; flex: none; border-radius: 4px; overflow: hidden; background: var(--bg-3); container-type: inline-size; }
  img { width: 100%; height: 100%; object-fit: cover; object-position: top left; display: block; filter: saturate(.9); }
  .tc { width: 100%; height: 100%; display: flex; flex-direction: column; justify-content: center; gap: 4cqi; padding: 8cqi 9cqi; color: #f3f3f3; }
  .big { font: 700 19cqi/1.05 var(--sans); letter-spacing: -.02em; overflow-wrap: anywhere; display: -webkit-box; -webkit-line-clamp: 2; line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
  .big.long { font-size: 13cqi; }
  /* the caption sits on its own chip: WCAG AA (4.5:1) whatever part of the card is under it,
     in both themes (the card colors do not change with the theme) */
  .cap { font: 600 clamp(10.5px, 7.5cqi, 13px)/1.3 var(--sans); color: #fff; background: rgba(10, 12, 20, .62); border-radius: 4px; padding: 1px 6px;
    width: max-content; max-width: 100%; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .k-tabs { background: linear-gradient(140deg, #2d3444, #1f2430); } .k-tabs .big { color: #efbb45; }
  .k-switch { background: linear-gradient(140deg, #1c2a44, #15191f); } .k-switch .big { color: #4cc39b; }
  .k-away { background: linear-gradient(#cfe0f1, #f4efe4); } .k-away .tc { color: #3b4252; } .k-away .cap { color: #22232a; background: rgba(255, 255, 255, .85); } .k-away .big { font-family: var(--hand); font-size: 26cqi; }
  .k-file { background: linear-gradient(140deg, #263759, #1c2a44); }
  .k-moon { background: radial-gradient(circle at 78% 26%, #fff6cf 0 9%, transparent 10%), #0f1422; } .k-moon .big { color: #fff6cf; }
  .k-focus { background: linear-gradient(140deg, #c2543f, #5a2f6b); }
  .k-none { background: var(--bg-3); } .k-none .tc { color: var(--ink-3); }
  @media (max-width: 560px) { .thumb { width: 84px; aspect-ratio: 1; } }
</style>
