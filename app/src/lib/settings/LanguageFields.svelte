<script lang="ts">
  // [language] in pipestory.toml (docs/I18N.md): the app's language ("auto" follows
  // Windows) and, separately, the language the storyteller writes in.
  import { untrack } from "svelte";
  import type { ConfigShow, SettingsValues } from "../settings-types";
  import FieldError from "./FieldError.svelte";
  import { LANGS, normalize, resolve, t } from "../i18n.svelte";

  let { values = $bindable(), info = null, errors = {}, onchange }: {
    values: SettingsValues; info?: ConfigShow | null; errors?: Record<string, string>; onchange?: (pref: string) => void;
  } = $props();

  untrack(() => { values.language ??= { app: "auto", stories: "same" }; });
  const system = $derived(normalize(info?.system_language) ?? resolve("auto"));
  const systemName = $derived(LANGS.find((l) => l.code === system)?.name ?? system);
</script>

{#if values.language}
<fieldset class="group" data-testid="language">
  <legend>{t("ui.language.legend")}</legend>
  <div class="grid2">
    <div>
      <label for="l-app">{t("ui.language.app")}</label>
      <select id="l-app" bind:value={values.language.app} onchange={() => onchange?.(values.language!.app)}>
        <option value="auto">{t("ui.language.auto", { name: systemName })}</option>
        {#each LANGS as l (l.code)}<option value={l.code}>{l.name}</option>{/each}
      </select>
      <p class="hint">{t("ui.language.app_hint")}</p>
      <FieldError {errors} name="language.app" />
    </div>
    <div>
      <label for="l-stories">{t("ui.language.stories")}</label>
      <select id="l-stories" bind:value={values.language.stories}>
        <option value="same">{t("ui.language.same")}</option>
        {#each LANGS as l (l.code)}<option value={l.code}>{l.name}</option>{/each}
      </select>
      <p class="hint">{t("ui.language.stories_hint")}</p>
      <FieldError {errors} name="language.stories" />
    </div>
  </div>
</fieldset>
{/if}
