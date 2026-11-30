<script lang="ts">
  import type { SettingsValues } from "../settings-types";
  import FieldError from "./FieldError.svelte";
  import Required from "./Required.svelte";
  import { t } from "../i18n.svelte";

  let { values = $bindable(), errors = {} }: { values: SettingsValues; errors?: Record<string, string> } = $props();
</script>

<fieldset class="group">
  <legend>{t("ui.settings.voice.legend")}</legend>
  <label for="v-model">{t("ui.settings.voice.model")}</label>
  <select id="v-model" bind:value={values.voice!.whisper_model}>
    <option value="small">{t("ui.settings.voice.small")}</option>
    <option value="base">{t("ui.settings.voice.base")}</option>
    <option value="tiny">{t("ui.settings.voice.tiny")}</option>
  </select>
  <p class="hint">{t("ui.settings.voice.hint")}</p>
  <FieldError {errors} name="voice.whisper_model" />
  <label for="v-keep">{t("ui.settings.voice.keep")}<Required field="voice.keep_audio_days" {values} /></label>
  <input id="v-keep" type="number" min="1" max="3650" bind:value={values.voice!.keep_audio_days} />
  <p class="hint">{t("ui.settings.voice.keep_hint")}</p>
  <FieldError {errors} name="voice.keep_audio_days" />
</fieldset>
