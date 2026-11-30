<script lang="ts">
  import { onMount } from "svelte";
  import { configReset, configSave, configShow, openDataFolder } from "./api";
  import type { ConfigShow, SettingsValues } from "./settings-types";
  import AppFields from "./settings/AppFields.svelte";
  import VoiceFields from "./settings/VoiceFields.svelte";
  import ScreenshotFields from "./settings/ScreenshotFields.svelte";
  import ModesFields from "./settings/ModesFields.svelte";
  import DayFields from "./settings/DayFields.svelte";
  import FieldError from "./settings/FieldError.svelte";
  import LanguageFields from "./settings/LanguageFields.svelte";
  import Souls from "./settings/Souls.svelte";
  import { t } from "./i18n.svelte";
  import { markInvalid, reveal, summarize, type Problem } from "./settings/validation";
  import { tick } from "svelte";
  import PhoneCompanion from "./settings/PhoneCompanion.svelte";
  import PrivacyFields from "./settings/PrivacyFields.svelte";
  import ProfileFields from "./settings/ProfileFields.svelte";
  import StorytellerFields from "./settings/StorytellerFields.svelte";

  let { onsaved }: { onsaved?: () => void } = $props();

  let info: ConfigShow | null = $state(null);
  let values: SettingsValues | null = $state(null);
  let errors: Record<string, string> = $state({});
  let status = $state("");
  let loadError = $state("");
  let saving = $state(false);
  let problems: Problem[] = $state([]);

  // red fields: aria-invalid + aria-describedby on every input with an error (after render)
  $effect(() => {
    const e = errors;
    tick().then(() => markInvalid(e));
  });

  async function load() {
    try {
      info = await configShow();
      const v = $state.snapshot(info.values) as SettingsValues;
      v.app ??= { autostart: true, morning_time: "08:30" };
      v.voice ??= { enabled: true, whisper_model: "small", keep_audio_days: 30, max_minutes: 10 };
      v.language ??= { app: "auto", stories: "same" };
      v.screenshots ??= { enabled: false, max_per_day: 200, polaroid_filter: true, exclude_apps: [], exclude_title_patterns: [], ocr_to_storyteller: "local_only" };
      values = v;
      loadError = "";
    } catch (e) {
      loadError = String(e);
    }
  }

  async function save() {
    if (!values) return;
    saving = true;
    status = "";
    try {
      const r = await configSave($state.snapshot(values) as SettingsValues);
      errors = r.errors ?? {};
      problems = r.ok ? [] : summarize(errors, values);
      if (r.ok) {
        status = t("ui.settings.saved");
        await load();
        onsaved?.();
      } else {
        status = t("ui.settings.fix_fields", { count: problems.length, list: problems.map((p) => p.label).join(", ") });
        await tick();
        if (problems[0]) reveal(problems[0].input);
      }
    } catch (e) {
      status = t("ui.settings.save_failed", { error: String(e) });
    } finally {
      saving = false;
    }
  }

  async function reset() {
    const r = await configReset();
    status = r.backup ? t("ui.settings.reset_backup", { path: r.backup }) : t("ui.settings.reset_done");
    await load();
  }

  onMount(load);
</script>

<section class="col page" aria-label={t("ui.app.settings")}>
  <h1 class="page-title">{t("ui.app.settings")}</h1>
  {#if loadError}
    <p class="notice err" role="alert">{loadError}</p>
  {/if}
  {#if info && !info.ok}
    <div class="notice err" role="alert">
      <p><b>{t("ui.settings.broken")}</b></p>
      <pre class="errtext">{info.error}</pre>
      <p>{t("ui.settings.broken_hint")}</p>
      <button type="button" class="btn primary" onclick={reset}>{t("ui.settings.reset")}</button>
    </div>
  {/if}
  {#if info && info.warnings.length}
    <div class="notice">{#each info.warnings as w (w)}<p>{w}</p>{/each}</div>
  {/if}

  {#if values && info}
    <p class="hint" data-testid="required-note">{t("ui.settings.required_note")}</p>
    <form onsubmit={(e) => { e.preventDefault(); save(); }} novalidate>
      <LanguageFields bind:values {info} {errors} />
      <StorytellerFields bind:llm={values.llm} {info} {errors} />
      <ProfileFields bind:values {errors} />
      <DayFields bind:values {errors} />
      <PrivacyFields bind:values {errors} />
      <AppFields bind:values {errors} />
      <VoiceFields bind:values {errors} />
      <ScreenshotFields bind:values {errors} />
      <ModesFields bind:values {errors} />
      <fieldset class="group">
        <legend>{t("ui.settings.folders")}</legend>
        <label for="f-data">{t("ui.settings.data")}</label>
        <div class="row">
          <input id="f-data" value={info.data_home} readonly />
          <button type="button" class="btn" data-action="open-data" onclick={() => openDataFolder()}>{t("ui.settings.open_data")}</button>
        </div>
        <label for="f-stories">{t("ui.settings.stories_dir")}</label>
        <input id="f-stories" bind:value={values.stories_dir} placeholder={info.stories_dir_effective} />
        <p class="hint">{t("ui.settings.stories_dir_hint", { path: info.stories_dir_effective })}</p>
        <FieldError {errors} name="stories_dir" />
      </fieldset>
      <div class="savebar">
        <button type="submit" class="btn primary" data-action="save-settings" disabled={saving}>{saving ? t("ui.common.saving") : t("ui.settings.save")}</button>
        {#if status}<p role="status" class:bad={Object.keys(errors).length > 0}>{status}</p>{/if}
      </div>
      {#if problems.length}
        <div class="notice err save-errors" role="alert" data-testid="save-errors">
          <b>{t("ui.settings.fix_fields", { count: problems.length, list: problems.map((p) => p.label).join(", ") })}</b>
          <ul>
            {#each problems as p (p.field)}
              <li data-field={p.field}>
                {#if p.input}<button type="button" onclick={() => reveal(p.input)}>{p.label}</button>{:else}<b>{p.label}</b>{/if}: {p.message}
              </li>
            {/each}
          </ul>
        </div>
      {/if}
    </form>
  {/if}
  <Souls defaultVoice={values?.narrator.default_voice ?? "roast"} onchanged={onsaved} />
  <PhoneCompanion />
</section>
