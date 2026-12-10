<script lang="ts">
  // 0.24 Settings: the opt-outs for the Share menu entry and the save toast, and where to find the tile and widget.
  import { setFeedback, setShareTarget, type PhoneState } from "./phone";
  import { t } from "$shared/i18n.svelte";

  let { state: st, onstate }: { state: PhoneState; onstate: (s: PhoneState) => void } = $props();
</script>

<div class="card" data-testid="phone-quick">
  <b>{t("phone.qol.settings.title")}</b>
  <label class="toggle"><span>{t("phone.qol.settings.share")}<br /><span class="hint">{t("phone.qol.settings.share_hint")}</span></span>
    <input type="checkbox" checked={st.share_target !== false} data-testid="share-toggle" onchange={async (e) => onstate(await setShareTarget(e.currentTarget.checked))} /></label>
  <label class="toggle"><span>{t("phone.qol.settings.feedback")}<br /><span class="hint">{t("phone.qol.settings.feedback_hint")}</span></span>
    <input type="checkbox" checked={st.feedback !== false} data-testid="feedback-toggle" onchange={async (e) => onstate(await setFeedback(e.currentTarget.checked))} /></label>
  <p class="hint">{t("phone.qol.settings.tile_hint")}</p>
</div>

<style>
  .toggle { margin-top: 12px; }
</style>
