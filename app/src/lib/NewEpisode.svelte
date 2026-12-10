<script lang="ts">
  // 0.17 Home: "Build new episode". Tells what happened since the last episode of today
  // (or since the day began). With too little new activity it says so instead of making
  // a filler episode; a failure offers "Try again".
  import { buildNewEpisode } from "./api";
  import Icon from "./Icon.svelte";
  import { t } from "./i18n.svelte";
  import type { NewEpisodeAnswer } from "./types";

  let { onbuilt }: { onbuilt: (id: string) => void } = $props();

  type State = { kind: "idle" } | { kind: "busy"; stage: "data" | "writing"; window?: string } | { kind: "answer"; a: NewEpisodeAnswer } | { kind: "error"; message: string };
  let st: State = $state({ kind: "idle" });

  async function build() {
    if (st.kind === "busy") return;
    st = { kind: "busy", stage: "data" };
    try {
      const a = await buildNewEpisode((e) => {
        if (e.stage === "writing") st = { kind: "busy", stage: "writing", window: String(e.window ?? "") };
      });
      if (a.action === "built" && a.id) {
        st = { kind: "idle" };
        onbuilt(a.id);
      } else if (a.action === "too_little" || a.action === "no_data") {
        st = { kind: "answer", a };
      } else {
        st = { kind: "error", message: a.message ?? "" };
      }
    } catch (e) {
      st = { kind: "error", message: e instanceof Error ? e.message : String(e) };
    }
  }
</script>

<section class="newep" data-testid="new-episode" aria-live="polite">
  {#if st.kind === "busy"}
    <p class="busy" role="status" data-testid="new-episode-busy">
      {st.stage === "writing" ? t("ui.feed.build_writing", { window: st.window ?? "" }) : t("ui.feed.build_reading")}
    </p>
  {:else}
    <button type="button" class="btn dark small" data-action="build-new-episode" onclick={build}><Icon name="doc" size="xs" />{t("ui.feed.build_new")}</button>
    {#if st.kind === "idle"}
      <span class="hint">{t("ui.feed.build_new_hint")}</span>
    {:else if st.kind === "answer"}
      <p class="hint" role="status" data-testid="new-episode-answer">
        {st.a.action === "no_data" ? t("ui.feed.build_no_data") : t("ui.feed.build_too_little", { since: st.a.since ?? "", minutes: st.a.minutes ?? 0, needed: `${st.a.needed_minutes ?? 10} min` })}
      </p>
    {:else}
      <p class="hint err" role="alert" data-testid="new-episode-error">{t("ui.feed.build_failed", { message: st.message })}</p>
      <button type="button" class="btn small" data-action="build-retry" onclick={build}>{t("ui.feed.build_retry")}</button>
    {/if}
  {/if}
</section>

<style>
  .newep { display: flex; flex-wrap: wrap; align-items: center; gap: 10px 14px; margin: 24px 0 0; }
  .hint { color: var(--ink-2); font-size: 13.5px; margin: 0; }
  .hint.err { color: var(--err, #b3261e); }
  .busy { margin: 0; font-size: 14px; color: var(--ink-2); }
</style>
