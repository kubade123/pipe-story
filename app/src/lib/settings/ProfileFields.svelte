<script lang="ts">
  import type { SettingsValues } from "../settings-types";
  import FieldError from "./FieldError.svelte";
  import ListArea from "./ListArea.svelte";
  import { t } from "../i18n.svelte";

  let { values = $bindable(), errors = {} }: { values: SettingsValues; errors?: Record<string, string> } = $props();
</script>

<fieldset class="group">
  <legend>{t("ui.settings.profile.legend")}</legend>
  <p class="hint">{t("ui.settings.profile.hint")}</p>
  <div class="grid2">
    <div><label for="p-name">{t("ui.settings.profile.name")}</label><input id="p-name" bind:value={values.profile.name} /><FieldError {errors} name="profile.name" /></div>
    <div><label for="p-role">{t("ui.settings.profile.role")}</label><input id="p-role" bind:value={values.profile.role} placeholder={t("ui.settings.profile.role_ph")} /><FieldError {errors} name="profile.role" /></div>
    <div><label for="p-city">{t("ui.settings.profile.city")}</label><input id="p-city" bind:value={values.profile.city} placeholder="Jakarta" /><FieldError {errors} name="profile.city" /></div>
    <div><label for="p-goal">{t("ui.settings.profile.goal")}</label><input id="p-goal" bind:value={values.profile.weekly_goal} placeholder={t("ui.settings.profile.goal_ph")} /><FieldError {errors} name="profile.weekly_goal" /></div>
  </div>
  <label for="p-jokes">{t("ui.settings.profile.jokes")}</label>
  <ListArea id="p-jokes" bind:value={values.profile.inside_jokes} placeholder={t("ui.settings.profile.jokes_ph")} />
  <label for="p-avoid">{t("ui.settings.profile.avoid")}</label>
  <ListArea id="p-avoid" bind:value={values.profile.avoid_topics} placeholder={t("ui.settings.profile.avoid_ph")} />
</fieldset>
