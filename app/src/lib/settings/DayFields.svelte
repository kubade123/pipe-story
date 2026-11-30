<script lang="ts">
  import type { SettingsValues } from "../settings-types";
  import FieldError from "./FieldError.svelte";
  import Required from "./Required.svelte";
  import { t } from "../i18n.svelte";
  import { soulList } from "../api";
  import { BUILTIN_VOICES, type Soul } from "../types";

  let { values = $bindable(), errors = {} }: { values: SettingsValues; errors?: Record<string, string> } = $props();
  let souls: Soul[] = $state([]);
  $effect(() => { soulList().then((r) => (souls = (r.souls ?? []).filter((s) => !s.builtin && !s.errors?.name))).catch(() => null); });
</script>

<fieldset class="group">
  <legend>{t("ui.settings.day.legend")}</legend>
  <div class="grid2">
    <div>
      <label for="d-start">{t("ui.settings.day.start")}<Required field="day_start" {values} /></label>
      <input id="d-start" type="time" bind:value={values.day_start} />
      <p class="hint">{t("ui.settings.day.start_hint")}</p>
      <FieldError {errors} name="day_start" />
    </div>
    <div>
      <label for="d-tz">{t("ui.settings.day.tz")}<Required field="timezone" {values} /></label>
      <input id="d-tz" list="tz-list" bind:value={values.timezone} />
      <datalist id="tz-list"><option value="system"></option><option value="+07:00"></option><option value="+08:00"></option><option value="+09:00"></option><option value="UTC"></option></datalist>
      <p class="hint">{t("ui.settings.day.tz_hint")}</p>
      <FieldError {errors} name="timezone" />
    </div>
    <div>
      <label for="d-voice">{t("ui.settings.day.voice")}</label>
      <select id="d-voice" bind:value={values.narrator.default_voice}>
        {#each BUILTIN_VOICES as v (v)}<option value={v}>{t(`ui.settings.day.voice_${v}`)}</option>{/each}
        {#each souls as s (s.slug)}<option value={s.slug}>{s.name}</option>{/each}
      </select>
      <FieldError {errors} name="narrator.default_voice" />
    </div>
    <div>
      <label for="d-register">{t("ui.settings.day.register")}</label>
      <select id="d-register" value={values.narrator.id_register ?? "auto"} onchange={(e) => (values.narrator.id_register = e.currentTarget.value as "auto" | "aku-kamu" | "gue-lo")}>
        <option value="auto">{t("ui.settings.day.register_auto")}</option>
        <option value="aku-kamu">{t("ui.settings.day.register_aku")}</option>
        <option value="gue-lo">{t("ui.settings.day.register_gue")}</option>
      </select>
      <p class="hint">{t("ui.settings.day.register_hint")}</p>
      <FieldError {errors} name="narrator.id_register" />
    </div>
  </div>
</fieldset>
