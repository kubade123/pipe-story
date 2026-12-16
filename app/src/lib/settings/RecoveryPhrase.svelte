<script lang="ts">
  // The recovery phrase (docs/RELAY.md §2.3): 24 words shown once, then 3 of them typed back.
  // Only the phrase's key is kept on this PC, never the words; "Make a new phrase" replaces it.
  import { onDestroy, onMount } from "svelte";
  import { relayPhraseCancel, relayPhraseConfirm, relayPhraseNew } from "../relay";
  import type { RelayStatus } from "../relay";
  import { t, tmsg } from "../i18n.svelte";

  let { ondone }: { ondone: (st: RelayStatus | null) => void } = $props();

  let words = $state<string[]>([]);
  let ask = $state<number[]>([]);
  let answers = $state<string[]>(["", "", ""]);
  let step = $state<"show" | "confirm">("show");
  let note = $state("");
  let busy = $state(false);

  onMount(async () => {
    try {
      const p = await relayPhraseNew();
      words = p.words;
      ask = p.ask;
    } catch (e) {
      note = tmsg(e);
    }
  });

  // the words leave memory as soon as the panel closes
  function forget() {
    words.fill("");
    words = [];
    answers = ["", "", ""];
  }
  onDestroy(forget);

  async function confirm() {
    busy = true;
    note = "";
    try {
      const st = await relayPhraseConfirm(answers.map((a) => a.trim()));
      forget();
      ondone(st);
    } catch (e) {
      note = tmsg(e);
    } finally {
      busy = false;
    }
  }

  async function later() {
    await relayPhraseCancel().catch(() => {});
    forget();
    ondone(null);
  }
</script>

<section class="phrase" aria-label={t("ui.recovery.title")} data-testid="recovery-phrase">
  <h3>{t("ui.recovery.title")}</h3>
  {#if step === "show"}
    <p>{t("ui.recovery.intro")}</p>
    <p class="notice">{t("ui.recovery.warn")}</p>
    {#if words.length}
      <ol class="words" aria-label={t("ui.recovery.words")}>
        {#each words as w, i (i)}<li><span class="n">{i + 1}</span> <span class="w">{w}</span></li>{/each}
      </ol>
    {/if}
    <p class="buttons">
      <button type="button" class="btn primary" data-action="phrase-written" disabled={!words.length} onclick={() => (step = "confirm")}>{t("ui.recovery.written")}</button>
      <button type="button" class="btn" onclick={later}>{t("ui.recovery.later")}</button>
    </p>
  {:else}
    <p>{t("ui.recovery.confirm_hint")}</p>
    <div class="ask">
      {#each ask as n, i (n)}
        <label>{t("ui.recovery.word_n", { n })}
          <input type="text" autocomplete="off" autocapitalize="off" spellcheck="false" bind:value={answers[i]} />
        </label>
      {/each}
    </div>
    <p class="buttons">
      <button type="button" class="btn primary" data-action="phrase-confirm" disabled={busy || answers.some((a) => !a.trim())} onclick={confirm}>{t("ui.recovery.confirm")}</button>
      <button type="button" class="btn" onclick={() => { step = "show"; note = ""; }}>{t("ui.recovery.show_again")}</button>
    </p>
  {/if}
  {#if note}<p class="notice err" role="alert">{note}</p>{/if}
</section>

<style>
  .phrase { border: 1px solid var(--line, #8884); border-radius: 10px; padding: 12px 14px; margin: 10px 0; }
  .phrase h3 { margin: 0 0 6px; font-size: 1.05em; }
  .words { list-style: none; padding: 0; margin: 10px 0; display: grid; grid-template-columns: repeat(auto-fill, minmax(130px, 1fr)); gap: 6px 12px; }
  .words li { font-family: ui-monospace, monospace; user-select: text; }
  .words .n { display: inline-block; min-width: 2ch; text-align: right; opacity: 0.6; }
  .words .w { font-weight: 600; }
  .ask { display: flex; flex-wrap: wrap; gap: 10px; }
  .ask label { display: grid; gap: 4px; }
  .ask input { width: 150px; }
  .buttons { display: flex; flex-wrap: wrap; gap: 8px; }
</style>
