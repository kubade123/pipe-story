<script lang="ts">
  // Settings: the weekly boss fight on/off (on by default).
  import { t } from "../i18n.svelte";
  import type { SettingsValues } from "../settings-types";
  import Row from "./Row.svelte";

  let { values = $bindable() }: { values: SettingsValues } = $props();
  const init = () => (values.boss ??= { enabled: true });
  init();
</script>

<Row label={t("ui.boss.setting")} hint={t("ui.boss.setting_hint")} for="boss-on">
  <span class="switch"><input id="boss-on" type="checkbox" bind:checked={values.boss!.enabled} data-testid="boss-enabled" /><i></i></span>
</Row>
