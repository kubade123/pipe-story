<script lang="ts">
  // A "polaroid" for one act: a generated snapshot card (M3), drawn from the
  // beat's facts with real app icons and Chrome's local favicons when the
  // pipeline found them, else a colored monogram. Decorative: the caption and
  // a text alternative carry the meaning.
  import { onMount } from "svelte";
  import { readShot } from "./api";
  import { t } from "./i18n.svelte";
  import { appColor, monogram } from "./text";
  import type { Photo } from "./types";

  let { photo, tilt = -2, date = "", onremove }: { photo: Photo; tilt?: number; date?: string; onremove?: (shotId: string) => void } = $props();

  // M5: a real screenshot (blurred where OCR found private text, polaroid filter)
  let src: string | null = $state(null);
  let failed = $state(false);
  let confirming = $state(false);
  onMount(() => {
    if (photo.kind === "shot" && photo.image && date) {
      readShot(date, photo.image).then((u) => (src = u)).catch(() => (failed = true));
    }
  });

  const alt = $derived(`${photo.caption}${photo.lines.length ? ": " + photo.lines.map((l) => l.label).join(", ") : ""}`);
</script>

{#snippet badge(label: string, icon: string | null, app?: string | null)}
  {#if icon}
    <img class="ico" src={icon} alt="" width="16" height="16" />
  {:else}
    <span class="ico mono" style="background:{appColor(app ?? label)}">{monogram(label)}</span>
  {/if}
{/snippet}

<figure class="polaroid drop" style="--tilt:{tilt}deg" data-kind={photo.kind} data-testid="polaroid">
  <div class="photo k-{photo.kind}" role="img" aria-label={alt}>
    {#if photo.kind === "shot"}
      {#if src}<img class="shot" {src} alt="" />{:else if failed}<span class="missing">{t("ui.polaroid.missing")}</span>{/if}
    {:else if photo.kind === "tabs"}
      {#each photo.lines as l (l.label)}
        <div class="tab">{@render badge(l.label, l.icon)}<span>{l.label}</span></div>
      {/each}
      <div class="big">{photo.big}</div>
    {:else if photo.kind === "switch"}
      <div class="apps">
        {#each photo.lines as l (l.label)}<div class="win">{@render badge(l.label, l.icon)}<span>{l.label}</span></div>{/each}
      </div>
      <div class="big">{photo.big}</div>
    {:else if photo.kind === "away"}
      <div class="brb">{photo.big}</div>
      {#each photo.lines as l (l.label)}<small>{@render badge((l as { app?: string }).app ?? l.label.replace(/^last seen: /, ""), l.icon)}{l.label}</small>{/each}
    {:else if photo.kind === "file"}
      <div class="f ok">{photo.big}</div>
      {#each photo.lines as l (l.label)}<div class="f">{@render badge(l.label, l.icon)}{l.label}{l.value ? ` · ${l.value}` : ""}</div>{/each}
    {:else if photo.kind === "moon"}
      <code>{#each photo.lines as l (l.label)}&gt; {l.label}<br />{/each}</code>
      <div class="big">{photo.big}</div>
    {:else}
      <div class="hero-ico">
        {#if photo.lines[0]}{@render badge(photo.lines[0].label, photo.lines[0].icon, photo.app)}{/if}
      </div>
      <div class="big">{photo.big}</div>
      <div class="apps row-apps">
        {#each photo.lines as l (l.label)}<span>{@render badge(l.label, l.icon)}{l.label}</span>{/each}
      </div>
    {/if}
  </div>
  {#if photo.kind === "shot" && photo.shot_id && onremove}
    <button type="button" class="remove" onclick={() => (confirming ? onremove?.(photo.shot_id!) : (confirming = true))}>
      {confirming ? t("ui.polaroid.confirm") : t("ui.polaroid.remove")}
    </button>
  {/if}
  <figcaption>{photo.caption}</figcaption>
</figure>

<style>
  .photo { aspect-ratio: 1 / 1; max-width: 100%; position: relative; overflow: hidden; display: grid; place-items: center; font-family: var(--mono); container-type: inline-size; }
  .ico { width: 16px; height: 16px; border-radius: 3px; flex: none; display: inline-grid; place-items: center; vertical-align: -3px; margin-right: 6px; }
  .mono { font: 700 8px/1 var(--mono); color: #fff; }
  /* sizes follow the card (container units): nothing is cut off on a narrow phone */
  .big { font: 700 clamp(15px, 14cqi, 34px)/1.1 var(--mono); text-align: center; margin-top: 8px; overflow-wrap: anywhere; max-width: 100%; }

  .k-tabs { background: #1f2430; align-content: start; padding: 6cqi; gap: 6px; }
  .k-tabs .tab { height: 22px; width: 100%; border-radius: 5px 5px 0 0; background: #2d3444; display: flex; align-items: center; padding: 0 6px; font: 600 10px/1 var(--mono); color: #cfd5e2; white-space: nowrap; overflow: hidden; }
  .k-tabs .tab span { overflow: hidden; text-overflow: ellipsis; }
  .k-tabs .big { color: #efbb45; }

  .k-switch { background: #15191f; align-content: center; padding: 16px; gap: 6px; }
  .k-switch .apps { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; width: 100%; }
  .k-switch .win { border-radius: 6px; padding: 8px; font: 600 10px/1.4 var(--mono); color: #cfd5e2; background: #1c2a44; border: 1px solid #3c6fd6; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .k-switch .big { color: #4cc39b; }

  .k-away { background: linear-gradient(#cfe0f1, #f4efe4); color: #3b4252; align-content: center; }
  .k-away .brb { font: 700 clamp(26px, 22cqi, 52px)/1 var(--hand); }
  .k-away small { position: absolute; bottom: 12px; left: 8px; right: 8px; text-align: center; font: 500 clamp(9px, 4.6cqi, 11px) var(--mono); color: #6a7182; overflow-wrap: anywhere; }

  .k-file { background: #1c2a44; padding: 8cqi; align-content: center; gap: 8px; font: 600 clamp(9px, 4.8cqi, 11px)/1.5 var(--mono); color: #cfd5e2; }
  .k-file .f { padding: 4px 8px; border-radius: 4px; background: #263759; overflow-wrap: anywhere; }
  .k-file .f.ok { background: #2e9b78; color: #fff; font-size: 13px; }

  .k-moon { background: radial-gradient(circle at 70% 28%, #fff6cf 0 13%, transparent 14%), #0f1422; align-content: end; padding: 16px; justify-items: start; }
  .k-moon code { font: 600 clamp(9px, 4.8cqi, 11px)/1.6 var(--mono); color: #8ee6b4; overflow-wrap: anywhere; }
  .k-moon .big { color: #fff6cf; font-size: clamp(14px, 10cqi, 24px); }

  .k-focus { background: #f3efe4; color: #22232a; align-content: center; gap: 4px; padding: 16px; }
  .k-focus .hero-ico .ico { width: clamp(32px, 24cqi, 56px); height: clamp(32px, 24cqi, 56px); border-radius: 12px; margin: 0; font-size: clamp(12px, 8cqi, 18px); }
  .k-focus .big { color: #22232a; }
  .k-focus .row-apps { display: flex; flex-wrap: wrap; gap: 4px 10px; justify-content: center; font: 600 clamp(8px, 4.2cqi, 10px)/1.4 var(--mono); color: #5c5f68; max-width: 100%; }

  .k-shot { background: #111; }
  .shot { width: 100%; height: 100%; object-fit: cover; object-position: top left; display: block; }
  .missing { font: 500 11px var(--mono); color: #aaa; }
  .remove { position: absolute; top: 18px; right: 18px; font: 600 10px var(--mono); background: rgba(255, 255, 255, .9); color: #22232a;
    border: 1px solid #ccc; border-radius: 999px; padding: 3px 8px; cursor: pointer; opacity: 0; transition: opacity .2s; }
  .polaroid:hover .remove, .remove:focus-visible, .polaroid:focus-within .remove { opacity: 1; }
  @media (hover: none) { .remove { opacity: 1; } }
</style>
