<script lang="ts">
  import type { StripSegment } from "./types";
  import { tl } from "./i18n.svelte";
  import { appColor, appLabel } from "./text";

  let { strip, dayStart = "04:00", lang = "en" }: { strip: StripSegment[]; dayStart?: string; lang?: string } = $props();
  const S = $derived(tl(lang));

  const W = 1440, Y = 8, H = 34;
  const startHour = $derived(parseInt(dayStart.slice(0, 2), 10) || 4);
  const ticks = $derived([0, 4, 8, 12, 16, 20, 24].map((h, i) => ({
    x: h * 60,
    label: `${String((startHour + h) % 24).padStart(2, "0")}:00`,
    anchor: i === 0 ? "start" : i === 6 ? "end" : "middle",
  })));
  const legend = $derived.by(() => {
    const per = new Map<string, number>();
    for (const [a, b, app, state] of strip) {
      if (app && state !== "idle") per.set(app, (per.get(app) ?? 0) + (b - a));
    }
    return [...per.entries()].sort((x, y) => y[1] - x[1]).slice(0, 6).map(([app]) => app);
  });

  function seg(s: StripSegment) {
    const [a, b, app, state] = s;
    const x = Math.max(0, a), w = Math.max(1, Math.min(W, b) - x);
    if (state === "locked") return { x, w, y: Y + H - 6, h: 6, fill: "var(--a-locked)" };
    if (state === "idle") return { x, w, y: Y + H - 12, h: 12, fill: "var(--a-idle)" };
    if (state === "passive") return { x, w, y: Y + 10, h: H - 10, fill: appColor(app) };
    return { x, w, y: Y, h: H, fill: appColor(app) };
  }
  function hm(min: number) {
    const t = Math.round(min) + startHour * 60;
    return `${String(Math.floor(t / 60) % 24).padStart(2, "0")}:${String(t % 60).padStart(2, "0")}`;
  }
</script>

<div class="band">
  <svg viewBox="0 0 {W} 78" role="img" aria-label={S("ui.strip.aria", { from: ticks[0].label, to: ticks[6].label })}>
    <rect x="0" y={Y} width={W} height={H} rx="6" fill="var(--rail-faint)" />
    {#each strip as s, i (i)}
      {@const r = seg(s)}
      <rect x={r.x} y={r.y} width={r.w} height={r.h} fill={r.fill}>
        <title>{hm(s[0])}–{hm(s[1])} · {appLabel(s[2])} · {S(`ui.strip.state.${s[3]}`)}</title>
      </rect>
    {/each}
    {#each ticks as t (t.x)}
      <text x={t.x} y="72" text-anchor={t.anchor}>{t.label}</text>
    {/each}
  </svg>
</div>
<div class="legend">
  {#each legend as app (app)}
    <span><i style="background:{appColor(app)}"></i>{appLabel(app)}</span>
  {/each}
  <span><i style="background:var(--a-idle);outline:1px solid var(--rule)"></i>{S("ui.strip.away")}</span>
</div>
