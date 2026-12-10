<script lang="ts">
  // 0.24 Share into PipeStory: a small confirm sheet. A shared picture becomes one of the day's own
  // pictures, shared text or a link becomes a text note. Nothing is saved until "Add" is tapped.
  import { defaultNoteDay, errText, shareDiscard, shareSave, type PhoneState, type SharedItem } from "./phone";
  import { t } from "$shared/i18n.svelte";

  let { item, onclose, onstate }: { item: SharedItem; onclose: () => void; onstate?: (s: PhoneState) => void } = $props();
  const today = defaultNoteDay();
  const yesterday = defaultNoteDay(new Date(Date.now() - 24 * 3600 * 1000));
  let day = $state(today);
  let caption = $state("");
  let busy = $state(false);
  let problem = $state("");
  const image = $derived(item.kind === "image");

  async function add() {
    busy = true;
    problem = "";
    try {
      const r = await shareSave(item.id, day, caption);
      onstate?.(r.state);
      onclose();
    } catch (e) {
      problem = errText(e);
      busy = false;
    }
  }
  async function cancel() {
    await shareDiscard().catch(() => null);
    onclose();
  }
</script>

<div class="sheet-back" role="presentation">
  <div class="sheet" role="dialog" aria-modal="true" aria-label={image ? t("phone.qol.share.title_image") : t("phone.qol.share.title_text")} data-testid="share-sheet">
    <h2>{image ? t("phone.qol.share.title_image") : t("phone.qol.share.title_text")}</h2>
    {#if image && item.preview}
      <img class="shared-pic" src={item.preview} alt={t("phone.qol.picture")} />
    {:else if item.text}
      <p class="shared-text" data-testid="share-text">{item.text.slice(0, 400)}</p>
    {/if}

    <div class="field" id="shareday">{t("phone.qol.share.day")}</div>
    <div class="seg" role="radiogroup" aria-labelledby="shareday">
      <button type="button" role="radio" aria-checked={day === today} data-action="share-today" onclick={() => (day = today)}>{t("phone.qol.share.today")}</button>
      <button type="button" role="radio" aria-checked={day === yesterday} data-action="share-yesterday" onclick={() => (day = yesterday)}>{t("phone.qol.share.yesterday")}</button>
    </div>

    <label class="field" for="sharecap">{image ? t("phone.qol.share.caption_picture") : t("phone.qol.share.caption_text")}</label>
    <input id="sharecap" type="text" bind:value={caption} maxlength={image ? 140 : 1000} />
    <p class="hint">{image ? t("phone.qol.share.picture_hint") : t("phone.qol.share.text_hint")}</p>
    {#if problem}<p class="err" role="alert">{problem}</p>{/if}
    <div class="row">
      <button type="button" class="btn primary" data-action="share-add" disabled={busy} onclick={add}>{t("phone.qol.share.add")}</button>
      <button type="button" class="btn" data-action="share-cancel" disabled={busy} onclick={cancel}>{t("phone.qol.share.cancel")}</button>
    </div>
  </div>
</div>

<style>
  .sheet-back { position: fixed; inset: 0; z-index: 50; background: rgba(0, 0, 0, 0.45); display: flex; align-items: flex-end; }
  .sheet { width: 100%; max-width: 680px; margin: 0 auto; max-height: 90vh; overflow: auto; background: var(--paper); border-radius: 20px 20px 0 0;
    padding: 16px 16px calc(16px + var(--nav-inset)); }
  .sheet h2 { margin: 0 0 10px; font-size: 19px; }
  .shared-pic { display: block; max-width: 100%; max-height: 220px; margin: 0 auto 8px; border-radius: 10px; }
  .shared-text { margin: 0 0 8px; padding: 10px 12px; border-radius: 10px; background: var(--bg-2); overflow-wrap: anywhere; max-height: 140px; overflow: auto; white-space: pre-wrap; }
  .seg { display: flex; gap: 8px; }
  .seg button { flex: 1; min-height: 44px; border-radius: 10px; border: 1px solid var(--rule-2); background: var(--paper); color: var(--ink); font-size: 15px; }
  .seg button[aria-checked="true"] { background: var(--accent-soft); border-color: var(--rail); font-weight: 600; }
  .row { display: flex; gap: 8px; margin-top: 8px; }
  .row .btn { flex: 1; }
  .sheet input { width: 100%; box-sizing: border-box; }
</style>
