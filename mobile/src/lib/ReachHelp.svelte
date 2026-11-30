<script lang="ts">
  // Shown when the phone's connection never reached the PC ("not reachable … timed out").
  import { t } from "$shared/i18n.svelte";
  import { unreachable } from "./phone";

  let { message, onretry }: { message: string; onretry?: () => void } = $props();
</script>

{#if unreachable(message)}
  <div class="card tint" data-testid="reach-help" role="note">
    <b>{t("phone.reach.title")}</b>
    <ul class="hint">
      <li>{t("phone.reach.wifi_1")}<b>{t("phone.reach.wifi_b")}</b>{t("phone.reach.wifi_2")}</li>
      <li>{t("phone.reach.vpn_1")}<b>{t("phone.reach.vpn_b")}</b>{t("phone.reach.vpn_2")}</li>
      <li>{t("phone.reach.pc_1")}<b>{t("ui.reach.title")}</b>{t("phone.reach.pc_2")}<b>{t("phone.reach.private")}</b>{t("phone.reach.pc_3")}<b>{t("ui.reach.repair")}</b>{t("phone.reach.pc_4")}</li>
      <li>{t("phone.reach.none")}</li>
    </ul>
    {#if onretry}<button type="button" class="btn primary" onclick={onretry}>{t("phone.reach.retry")}</button>{/if}
  </div>
{/if}
