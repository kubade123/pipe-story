<script lang="ts">
  // "?" help overlay: the keyboard shortcuts of the app (and the system-wide quick note).
  import { onMount } from "svelte";
  import { t } from "./i18n.svelte";

  let { onclose, quicknote = "" }: { onclose: () => void; quicknote?: string } = $props();
  let box: HTMLElement | undefined = $state();
  let before: Element | null = null;

  const rows = $derived<[string[], string][]>([
    [["Ctrl", "K"], t("ui.keys.palette")],
    [["?"], t("ui.keys.help")],
    [["←"], t("ui.keys.prev")],
    [["→"], t("ui.keys.next")],
    [["Esc"], t("ui.keys.back")],
  ]);
  const inPalette = $derived<[string[], string][]>([
    [["↑", "↓"], t("ui.keys.move")],
    [["Enter"], t("ui.keys.run")],
    [["Esc"], t("ui.keys.close")],
  ]);

  function onkeydown(e: KeyboardEvent) {
    if (e.key === "Escape" || e.key === "?") { e.preventDefault(); e.stopPropagation(); onclose(); }
    else if (e.key === "Tab") { e.preventDefault(); box?.focus(); }
  }
  onMount(() => {
    before = document.activeElement;
    box?.focus();
    return () => { if (before instanceof HTMLElement) before.focus?.(); };
  });
</script>

<div class="scrim" role="presentation" onmousedown={onclose}></div>
<div class="help" role="dialog" aria-modal="true" aria-label={t("ui.keys.title")} tabindex="-1" bind:this={box} {onkeydown} data-testid="shortcuts">
  <h2>{t("ui.keys.title")}</h2>
  <dl>
    {#each rows as [keys, what]}
      <dt>{#each keys as k, i}{#if i}<span class="plus">+</span>{/if}<kbd>{k}</kbd>{/each}</dt><dd>{what}</dd>
    {/each}
    <dt>{#if quicknote}{#each quicknote.split("+") as k, i}{#if i}<span class="plus">+</span>{/if}<kbd>{k}</kbd>{/each}{:else}<kbd>–</kbd>{/if}</dt>
    <dd>{quicknote ? t("ui.keys.quicknote") : t("ui.keys.quicknote_off")}</dd>
  </dl>
  <h3>{t("ui.keys.in_palette")}</h3>
  <dl>
    {#each inPalette as [keys, what]}
      <dt>{#each keys as k, i}{#if i}<span class="plus">+</span>{/if}<kbd>{k}</kbd>{/each}</dt><dd>{what}</dd>
    {/each}
  </dl>
  <p class="note">{t("ui.keys.typing")}</p>
  <button type="button" class="btn" onclick={onclose}>{t("ui.keys.close")}</button>
</div>

<style>
  .scrim { position: fixed; inset: 0; background: var(--scrim); z-index: 90; }
  .help { position: fixed; z-index: 91; top: 12vh; left: 50%; transform: translateX(-50%); width: min(520px, calc(100vw - 24px)); max-height: 76vh; overflow: auto; outline: 0;
    background: var(--bg-2); border: 1px solid var(--rule-2); border-radius: 14px; box-shadow: var(--pop); padding: 20px 24px; color: var(--ink); }
  h2 { margin: 0 0 12px; font-size: 18px; }
  h3 { margin: 18px 0 8px; font-size: 12px; text-transform: uppercase; letter-spacing: .08em; color: var(--ink-3); }
  dl { display: grid; grid-template-columns: auto 1fr; gap: 8px 16px; margin: 0; align-items: center; }
  dt { white-space: nowrap; }
  dd { margin: 0; color: var(--ink-2); font-size: 14px; }
  kbd { font: 600 12.5px var(--mono); border: 1px solid var(--rule-2); border-bottom-width: 2px; border-radius: 6px; padding: 2px 7px; background: var(--paper); }
  .plus { color: var(--ink-3); margin: 0 3px; }
  .note { color: var(--ink-3); font-size: 13px; margin: 16px 0; }
</style>
