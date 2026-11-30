<script lang="ts">
  import type { SettingsValues } from "../settings-types";
  import FieldError from "./FieldError.svelte";
  import Required from "./Required.svelte";
  import { t } from "../i18n.svelte";

  let { values = $bindable(), errors = {} }: { values: SettingsValues; errors?: Record<string, string> } = $props();
</script>

<fieldset class="group">
  <legend>{t("ui.settings.app.legend")}</legend>
  <label class="toggle" for="a-autostart">
    <input id="a-autostart" type="checkbox" bind:checked={values.app!.autostart} />
    {t("ui.settings.app.autostart")}
  </label>
  <p class="hint">{t("ui.settings.app.autostart_hint")}</p>
  <label for="a-morning">{t("ui.settings.app.morning")}<Required field="app.morning_time" {values} /></label>
  <input id="a-morning" type="time" bind:value={values.app!.morning_time} />
  <p class="hint">{t("ui.settings.app.morning_hint")}</p>
  <FieldError {errors} name="app.morning_time" />
</fieldset>
