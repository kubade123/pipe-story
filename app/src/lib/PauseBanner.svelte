<script lang="ts">
  // 0.16: "PC paused until 15:30 · phone recording" above every page while anything is
  // paused, with Resume (both sides). Follows the tray (the "tracking" event) and checks
  // again every 30 s, so a pause that runs out or one set from the phone shows up.
  import { onMount } from "svelte";
  import Icon from "./Icon.svelte";
  import { collector, onAppEvent, resumeTracking } from "./api";
  import { t } from "./i18n.svelte";
  import { anyPaused, pauseLine } from "./pause";
  import type { CollectorState } from "./settings-types";

  let col: CollectorState | null = $state(null);

  async function load() {
    try {
      col = await collector("status");
    } catch {
      // the banner is a hint; Health shows errors
    }
  }

  async function resume() {
    try {
      col = await resumeTracking("both");
    } catch {
      await load();
    }
  }

  onMount(() => {
    load();
    const un = onAppEvent<CollectorState>("tracking", (c) => (col = c));
    const timer = setInterval(load, 30_000);
    return () => { clearInterval(timer); un.then((f) => f()); };
  });
</script>

{#if col && anyPaused(col)}
  <div class="pausebanner" role="status" aria-label={t("ui.pause.banner_label")} data-testid="pause-banner">
    <Icon name="pause" size="sm" />
    <p class="msg">{pauseLine(col)}</p>
    <button type="button" class="btn small primary" data-action="banner-resume" onclick={resume}>{t("ui.pause.resume")}</button>
  </div>
{/if}

<style>
  .pausebanner { margin: 12px auto 0; max-width: 1040px; width: calc(100% - 32px); display: flex; align-items: center; gap: 10px; flex-wrap: wrap;
    border: 1px solid var(--rule-2); background: var(--accent-soft); border-radius: 12px; padding: 8px 14px; font-size: 14px; color: var(--ink); }
  .msg { margin: 0; flex: 1 1 220px; min-width: 0; font-weight: 600; }
</style>
