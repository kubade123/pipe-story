<script lang="ts">
  // Settings > App: the system-wide quick-note shortcut (on/off, and which keys). Press "Change", then
  // the new keys. Saved in [quicknote] of pipestory.toml; the app registers it with Windows after saving.
  import { t } from "../i18n.svelte";
  import { DEFAULT_HOTKEY, hotkeyFromEvent, quicknote } from "../quickNoteStore.svelte";
  import type { SettingsValues } from "../settings-types";
  import Row from "./Row.svelte";

  let { values = $bindable(), errors = {} }: { values: SettingsValues; errors?: Record<string, string> } = $props();
  let capturing = $state(false);
  let tooWeak = $state(false);

  function onkeydown(e: KeyboardEvent) {
    if (!capturing) return;
    e.preventDefault();
    e.stopPropagation();
    if (e.key === "Escape") { capturing = false; tooWeak = false; return; }
    if (["Control", "Alt", "Shift", "Meta"].includes(e.key)) return;
    const hk = hotkeyFromEvent(e);
    tooWeak = !hk;
    if (hk) { values.quicknote!.hotkey = hk; capturing = false; }
  }
</script>

<div class="sgroup" data-testid="quicknote-settings">
  <h2>{t("ui.quicknote.title")}</h2>
  <Row label={t("ui.quicknote.enabled")} hint={t("ui.quicknote.enabled_hint")} for="qn-enabled">
    <span class="switch"><input id="qn-enabled" type="checkbox" bind:checked={values.quicknote!.enabled} /><i></i></span>
  </Row>
  {#if values.quicknote!.enabled}
    <Row label={t("ui.quicknote.hotkey")} for="qn-hotkey" field="quicknote.hotkey" {values} {errors}>
      <button type="button" id="qn-hotkey" class="btn" data-nosave aria-live="polite" {onkeydown} onkeyup={(e) => capturing && e.preventDefault()} onblur={() => { capturing = false; tooWeak = false; }}
        onclick={() => { capturing = !capturing; tooWeak = false; }}>{capturing ? t("ui.quicknote.press") : values.quicknote!.hotkey}</button>
      {#if values.quicknote!.hotkey !== DEFAULT_HOTKEY}
        <button type="button" class="btn small" onclick={() => (values.quicknote!.hotkey = DEFAULT_HOTKEY)}>{t("ui.quicknote.reset")}</button>
      {/if}
      {#if tooWeak}<p class="sd" role="alert">{t("ui.quicknote.needs_mod")}</p>{/if}
      {#if quicknote.error}<p class="sd" role="alert" data-testid="quicknote-error">{t("ui.quicknote.taken", { error: quicknote.error })}</p>{/if}
    </Row>
  {/if}
</div>
