<script lang="ts">
  // 0.9 Settings sub-page: a row with a chevron that opens a side panel. Built on
  // <details> so the fields stay in the page (validation marks and reveals them; a
  // search finds them) and validation.reveal() opens the panel by itself.
  import type { Snippet } from "svelte";
  import Icon from "../Icon.svelte";
  import { t } from "../i18n.svelte";

  let { label, hint = "", value = "", crumb = "", id, bad = false, children, onclose }: {
    label: string; hint?: string; value?: string; crumb?: string; id: string; bad?: boolean; children: Snippet; onclose?: () => void;
  } = $props();
  let el: HTMLDetailsElement | undefined = $state();
  let open = $state(false);

  function close() {
    if (el) el.open = false;
    el?.querySelector("summary")?.focus();
    onclose?.();
  }
  function ontoggle() {
    open = !!el?.open;
    if (open) setTimeout(() => el?.querySelector<HTMLElement>(".sheet [data-back]")?.focus({ preventScroll: true }), 30);
  }
  function onkeydown(e: KeyboardEvent) {
    if (e.key === "Escape" && el?.open) { e.stopPropagation(); close(); }
  }
</script>

<!-- svelte-ignore a11y_no_noninteractive_element_interactions (Escape closes the panel) -->
<details class="subpage" bind:this={el} data-sub={id} {ontoggle} {onkeydown}>
  <summary class="srow click" class:bad>
    <span class="tx"><span class="st">{label}</span>{#if hint}<span class="sd">{hint}</span>{/if}</span>
    <span class="val">{#if value}<span class="vt">{value}</span>{/if}<Icon name="chev" size="sm" /></span>
  </summary>
  {#if open}<button type="button" class="sheetscrim" tabindex="-1" aria-label={t("ui.common.close")} onclick={close}></button>{/if}
  <div class="sheet" role="dialog" aria-modal={open ? "true" : undefined} aria-label={label}>
    <header>
      <button type="button" class="iconbtn" data-back aria-label={t("ui.common.back")} onclick={close}><Icon name="left" /></button>
      <div class="ht">{#if crumb}<div class="crumb">{crumb}</div>{/if}<b>{label}</b></div>
    </header>
    <div class="sb">
      {#if hint}<p class="hint">{hint}</p>{/if}
      {@render children()}
    </div>
    <footer><button type="button" class="btn primary" data-action="sub-done" onclick={close}>{t("ui.settings.done")}</button></footer>
  </div>
</details>
