<script lang="ts">
  // M7: one day, read as Story (the episode) or as Data, Portfolio, Learner or
  // Balance. Only the story is built in the morning; a mode page is built the
  // first time its tab is opened (the pipeline caches it).
  import type { Snippet } from "svelte";
  import ModeView from "./modes/ModeView.svelte";
  import { mt } from "./modes/strings";
  import type { ModeId, ModePage, PageMode } from "./modes/types";
  import "./modes/modes.css";

  let {
    date,
    mode = $bindable("story"),
    story,
    load,
    regenerate,
    readonly = false,
    modes = ["story", "data", "portfolio", "learner", "balance"],
  }: {
    date: string;
    mode?: ModeId;
    /** the Story tab (the episode view) */
    story: Snippet;
    load: (date: string, mode: PageMode) => Promise<ModePage | null>;
    regenerate?: (date: string, mode: PageMode) => Promise<ModePage>;
    readonly?: boolean;
    /** the tabs to offer (Balance can be hidden in Settings; the phone shows what the PC built) */
    modes?: ModeId[];
  } = $props();

  let page: ModePage | null = $state(null);
  let loading = $state(false);
  let busy = $state(false);
  let error: string | null = $state(null);
  let tabs: HTMLElement | undefined = $state();
  let seq = 0;

  const shown = $derived(modes.includes(mode) ? mode : "story");

  async function fetchPage(m: ModeId, d: string) {
    page = null;
    error = null;
    if (m === "story") return;
    const my = ++seq;
    loading = true;
    try {
      const p = await load(d, m);
      if (my === seq) page = p;
    } catch (e) {
      if (my === seq) error = e instanceof Error ? e.message : String(e);
    } finally {
      if (my === seq) loading = false;
    }
  }

  $effect(() => {
    fetchPage(shown, date);
  });

  async function rewrite() {
    if (!regenerate || shown === "story") return;
    busy = true;
    error = null;
    try {
      page = await regenerate(date, shown);
    } catch (e) {
      error = e instanceof Error ? e.message : String(e);
    } finally {
      busy = false;
    }
  }

  function select(m: ModeId) {
    mode = m;
  }

  function onkey(e: KeyboardEvent) {
    const i = modes.indexOf(shown);
    let j = -1;
    if (e.key === "ArrowRight") j = (i + 1) % modes.length;
    else if (e.key === "ArrowLeft") j = (i - 1 + modes.length) % modes.length;
    else if (e.key === "Home") j = 0;
    else if (e.key === "End") j = modes.length - 1;
    if (j < 0) return;
    e.preventDefault();
    select(modes[j]);
    tabs?.querySelectorAll<HTMLButtonElement>("[role=tab]")[j]?.focus();
  }
</script>

<div class="modetabs col" role="tablist" aria-label={mt("ui.modes.tabs.label")} tabindex="-1" bind:this={tabs} onkeydown={onkey} data-testid="mode-tabs">
  {#each modes as m (m)}
    <button type="button" role="tab" id="tab-{m}" aria-controls="panel-{m}" aria-selected={shown === m} tabindex={shown === m ? 0 : -1}
      class="modetab" data-testid="mode-tab-{m}" onclick={() => select(m)}>{mt(`ui.modes.tabs.${m}`)}</button>
  {/each}
</div>

<div role="tabpanel" id="panel-{shown}" aria-labelledby="tab-{shown}" data-testid="mode-panel-{shown}">
  {#if shown === "story"}
    {@render story()}
  {:else if loading}
    <p class="empty col" role="status" data-testid="mode-loading">{mt("ui.modes.loading", { mode: mt(`ui.modes.tabs.${shown}`) })}</p>
  {:else if error}
    <p class="notice err col" role="alert">{mt("ui.modes.failed", { mode: mt(`ui.modes.tabs.${shown}`), error })}</p>
  {:else if page}
    {#key `${page.story_date}/${page.mode}/${page.generated_at}`}
      <ModeView {page} {readonly} {busy} onrewrite={regenerate && !readonly ? rewrite : undefined} onchanged={() => fetchPage(shown, date)} />
    {/key}
  {:else}
    <p class="empty col">{mt("ui.modes.not_built", { mode: mt(`ui.modes.tabs.${shown}`) })}</p>
  {/if}
</div>
