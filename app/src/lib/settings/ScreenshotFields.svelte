<script lang="ts">
  import type { SettingsValues } from "../settings-types";
  import FieldError from "./FieldError.svelte";
  import ListArea from "./ListArea.svelte";
  import Required from "./Required.svelte";
  import { t } from "../i18n.svelte";

  let { values = $bindable(), errors = {} }: { values: SettingsValues; errors?: Record<string, string> } = $props();
</script>

<fieldset class="group">
  <legend>{t("ui.settings.shots.legend")}</legend>
  <label class="toggle" for="s-on">
    <input id="s-on" type="checkbox" bind:checked={values.screenshots!.enabled} />
    {t("ui.settings.shots.enable")}
  </label>
  <p class="hint">{t("ui.settings.shots.hint")}</p>
  <label class="toggle" for="s-pol">
    <input id="s-pol" type="checkbox" bind:checked={values.screenshots!.polaroid_filter} />
    {t("ui.settings.shots.polaroid")}
  </label>
  <label for="s-apps">{t("ui.settings.shots.apps")}</label>
  <ListArea id="s-apps" bind:value={values.screenshots!.exclude_apps} placeholder="Excel.exe" />
  <label for="s-titles">{t("ui.settings.shots.titles")}</label>
  <ListArea id="s-titles" bind:value={values.screenshots!.exclude_title_patterns} placeholder={t("ui.settings.profile.avoid_ph")} />
  <label for="s-ocr">{t("ui.settings.shots.ocr")}</label>
  <select id="s-ocr" bind:value={values.screenshots!.ocr_to_storyteller}>
    <option value="local_only">{t("ui.settings.shots.ocr_local")}</option>
    <option value="allowed">{t("ui.settings.shots.ocr_cloud")}</option>
    <option value="never">{t("ui.settings.shots.ocr_never")}</option>
  </select>
  <FieldError {errors} name="screenshots.ocr_to_storyteller" />
  <label for="s-max">{t("ui.settings.shots.max")}<Required field="screenshots.max_per_day" {values} /></label>
  <input id="s-max" type="number" min="1" max="500" bind:value={values.screenshots!.max_per_day} />
  <FieldError {errors} name="screenshots.max_per_day" />
</fieldset>
