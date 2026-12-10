<script lang="ts">
  // Settings: the weekly boss fight on/off (on by default).
  import { untrack } from "svelte";
  import { t } from "../i18n.svelte";
  import type { SettingsValues } from "../settings-types";
  import Row from "./Row.svelte";

  let { values = $bindable() }: { values: SettingsValues } = $props();
  // a local copy written back as the [boss] table (older settings files have none)
  let on = $state(untrack(() => values.boss?.enabled !== false));
  $effect(() => {
    values.boss = { enabled: on };
  });
</script>

<Row label={t("ui.boss.setting")} hint={t("ui.boss.setting_hint")} for="boss-on">
  <span class="switch"><input id="boss-on" type="checkbox" bind:checked={on} data-testid="boss-enabled" /><i></i></span>
</Row>
