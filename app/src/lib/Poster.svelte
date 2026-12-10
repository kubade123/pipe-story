<script lang="ts">
  // The episode as a movie poster (0.24): HTML-free SVG, drawn from data the pipeline
  // already holds (genre, tagline, title, date, cast, a chosen screenshot). No AI image,
  // no network. The photo is blurred and toned to the genre's two colours so nothing on
  // it can be read. Everything is an SVG attribute (no CSS classes) so the same markup
  // can be drawn onto a canvas for "Save poster".
  import { tl } from "./i18n.svelte";
  import { LOOKS, asGenre, credits, fitTitle, wrap } from "./poster";
  import type { CastMember, Poster } from "./types";

  let {
    poster,
    title,
    episodeNo,
    dateLabel = "",
    cast = [],
    src = null,
    lang = "en",
    variant = "full",
    uid = "p",
  }: {
    poster: Poster | null | undefined;
    title: string;
    episodeNo: number;
    dateLabel?: string;
    cast?: Pick<CastMember, "name" | "role">[];
    /** the background picture (a data URL); null = the genre's colours alone */
    src?: string | null;
    lang?: string;
    /** "thumb": the square card for lists (Home, phone) */
    variant?: "full" | "thumb";
    /** unique per instance: SVG ids are page-global */
    uid?: string;
  } = $props();

  const S = $derived(tl(lang));
  const genre = $derived(asGenre(poster?.genre) ?? "drama");
  const L = $derived(LOOKS[genre]);
  const full = $derived(variant === "full");
  const W = 600;
  const H = $derived(full ? 900 : 600);
  const cx = W / 2;
  const name = $derived(S(`ui.poster.genre.${genre}`));
  const badge = $derived(L.upper ? name.toUpperCase() : name);
  const shown = $derived(L.upper ? title.toUpperCase() : title);
  const T = $derived(full ? fitTitle(shown, 500, 4, L.wide + L.track, 92, 40) : fitTitle(shown, 440, 3, L.wide + L.track, 72, 40));
  const titleY = $derived(full ? 440 - ((T.lines.length - 1) * T.size * 1.08) / 2 : 300 - ((T.lines.length - 1) * T.size * 1.08) / 2);
  const tag = $derived(wrap(poster?.tagline ?? "", Math.floor(34 / L.fs), 3));
  const cred = $derived(wrap(credits(cast, lang), Math.floor(56 / L.fs), 3));
  const epLine = $derived(`${S("story.md.episode", { n: episodeNo })}${dateLabel ? " · " + dateLabel : ""}`);
  const badgeW = $derived(Math.min(440, badge.length * 17 * L.fs + 56));
  const id = (k: string) => `${uid}-${k}`;
  const shade = $derived(L.light ? "#ffffff" : "#000000");
  const label = $derived(`${name}: ${title}. ${poster?.tagline ?? ""}`);
</script>

<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="100%" preserveAspectRatio={full ? "xMidYMid meet" : "xMidYMid slice"}
  role="img" aria-label={label} data-testid="poster" data-genre={genre} data-variant={variant} style="display:block">
  <defs>
    <linearGradient id={id("bg")} x1="0" y1="0" x2="0.35" y2="1">
      <stop offset="0" stop-color={L.bg[0]} /><stop offset="1" stop-color={L.bg[1]} />
    </linearGradient>
    <linearGradient id={id("fade")} x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color={shade} stop-opacity="0.35" /><stop offset="0.5" stop-color={shade} stop-opacity="0.15" />
      <stop offset="1" stop-color={shade} stop-opacity="0.55" />
    </linearGradient>
    <!-- strong blur + a duotone: a screenshot becomes colour and shape, never readable text -->
    <filter id={id("duo")} x="-5%" y="-5%" width="110%" height="110%" color-interpolation-filters="sRGB">
      <feGaussianBlur stdDeviation="16" />
      <feColorMatrix type="matrix" values="0.33 0.33 0.33 0 0  0.33 0.33 0.33 0 0  0.33 0.33 0.33 0 0  0 0 0 1 0" />
      <feComponentTransfer>
        <feFuncR type="table" tableValues="{parseInt(L.duo[0].slice(1, 3), 16) / 255} {parseInt(L.duo[1].slice(1, 3), 16) / 255}" />
        <feFuncG type="table" tableValues="{parseInt(L.duo[0].slice(3, 5), 16) / 255} {parseInt(L.duo[1].slice(3, 5), 16) / 255}" />
        <feFuncB type="table" tableValues="{parseInt(L.duo[0].slice(5, 7), 16) / 255} {parseInt(L.duo[1].slice(5, 7), 16) / 255}" />
      </feComponentTransfer>
    </filter>
    <clipPath id={id("clip")}><rect width={W} height={H} /></clipPath>
  </defs>
  <g clip-path="url(#{id('clip')})">
    <rect width={W} height={H} fill="url(#{id('bg')})" />
    {#if src}
      <image href={src} x="-40" y="-40" width={W + 80} height={H + 80} preserveAspectRatio="xMidYMid slice" filter="url(#{id('duo')})" opacity="0.9" />
    {/if}
    <rect width={W} height={H} fill="url(#{id('fade')})" />
    <rect x="14" y="14" width={W - 28} height={H - 28} fill="none" stroke={L.accent} stroke-opacity="0.55" stroke-width="2" rx="6" />

    {#if full}
      <g font-family={L.font} fill={L.ink} text-anchor="middle">
        {#each tag as ln, i (i)}
          <text x={cx} y={96 + i * 30 * L.fs} font-size={24 * L.fs} font-style="italic" letter-spacing="1">{ln}</text>
        {/each}
        <g transform="rotate({L.tilt} {cx} {titleY})">
          {#each T.lines as ln, i (i)}
            <text x={cx} y={titleY + i * T.size * 1.08} font-size={T.size} font-weight={L.weight} font-style={L.italic ? "italic" : "normal"}
              letter-spacing={T.size * L.track} paint-order="stroke" stroke={shade} stroke-opacity="0.25" stroke-width="4">{ln}</text>
          {/each}
        </g>
        <rect x={cx - badgeW / 2} y="650" width={badgeW} height="50" rx="25" fill={L.accent} />
        <text x={cx} y="684" font-size={24 * L.fs} font-weight="800" letter-spacing="3" fill={L.light ? "#fff" : "#111"} font-family={L.font}>{badge}</text>
        <text x={cx} y="772" font-size={22 * L.fs} letter-spacing="2" fill={L.ink} font-family={L.font}>{epLine}</text>
        {#each cred as ln, i (i)}
          <text x={cx} y={822 + i * 26 * L.fs} font-size={19 * L.fs} fill={L.ink} fill-opacity="0.9" font-family={L.font}>{ln}</text>
        {/each}
      </g>
    {:else}
      <g font-family={L.font} fill={L.ink} text-anchor="middle">
        <rect x={cx - badgeW / 2} y="120" width={badgeW} height="54" rx="27" fill={L.accent} />
        <text x={cx} y="157" font-size={27 * L.fs} font-weight="800" letter-spacing="3" fill={L.light ? "#fff" : "#111"}>{badge}</text>
        <g transform="rotate({L.tilt} {cx} {titleY})">
          {#each T.lines as ln, i (i)}
            <text x={cx} y={titleY + i * T.size * 1.08} font-size={T.size} font-weight={L.weight} font-style={L.italic ? "italic" : "normal"}
              letter-spacing={T.size * L.track} paint-order="stroke" stroke={shade} stroke-opacity="0.25" stroke-width="4">{ln}</text>
          {/each}
        </g>
        <text x={cx} y="468" font-size={26 * L.fs} letter-spacing="2">{S("story.md.episode", { n: episodeNo })}</text>
      </g>
    {/if}
  </g>
</svg>
