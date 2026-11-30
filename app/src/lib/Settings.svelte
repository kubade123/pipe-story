<script lang="ts">
  import { onMount } from "svelte";
  import { configReset, configSave, configShow, openDataFolder } from "./api";
  import type { ConfigShow, SettingsValues } from "./settings-types";
  import AppFields from "./settings/AppFields.svelte";
  import VoiceFields from "./settings/VoiceFields.svelte";
  import ScreenshotFields from "./settings/ScreenshotFields.svelte";
  import DayFields from "./settings/DayFields.svelte";
  import FieldError from "./settings/FieldError.svelte";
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

  async function load() {
    try {
      info = await configShow();
      const v = $state.snapshot(info.values) as SettingsValues;
      v.app ??= { autostart: true, morning_time: "08:30" };
      v.voice ??= { enabled: true, whisper_model: "small", keep_audio_days: 30, max_minutes: 10 };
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
      if (r.ok) {
        status = "Saved.";
        await load();
        onsaved?.();
      } else {
        status = "Some fields need a fix (marked in red).";
        const first = Object.keys(errors)[0];
        if (first) document.getElementById(`err-${first}`)?.scrollIntoView({ block: "center" });
      }
    } catch (e) {
      status = `Could not save: ${e}`;
    } finally {
      saving = false;
    }
  }

  async function reset() {
    const r = await configReset();
    status = r.backup ? `Reset to defaults. Your old file is kept as ${r.backup}.` : "Reset to defaults.";
    await load();
  }

  onMount(load);
</script>

<section class="col page" aria-label="Settings">
  <h1 class="page-title">Settings</h1>
  {#if loadError}
    <p class="notice err" role="alert">{loadError}</p>
  {/if}
  {#if info && !info.ok}
    <div class="notice err" role="alert">
      <p><b>Your settings file cannot be read.</b></p>
      <pre class="errtext">{info.error}</pre>
      <p>Fix it in Notepad, or start again with the defaults (your current file is kept as a backup).</p>
      <button type="button" class="btn primary" onclick={reset}>Reset to defaults (keep a backup)</button>
    </div>
  {/if}
  {#if info && info.warnings.length}
    <div class="notice">{#each info.warnings as w (w)}<p>{w}</p>{/each}</div>
  {/if}

  {#if values && info}
    <form onsubmit={(e) => { e.preventDefault(); save(); }} novalidate>
      <StorytellerFields bind:llm={values.llm} {info} {errors} />
      <ProfileFields bind:values {errors} />
      <DayFields bind:values {errors} />
      <PrivacyFields bind:values {errors} />
      <AppFields bind:values {errors} />
      <VoiceFields bind:values {errors} />
      <ScreenshotFields bind:values {errors} />
      <fieldset class="group">
        <legend>Folders</legend>
        <label for="f-data">Your data and settings</label>
        <div class="row">
          <input id="f-data" value={info.data_home} readonly />
          <button type="button" class="btn" onclick={() => openDataFolder()}>Open data folder</button>
        </div>
        <label for="f-stories">Markdown episodes folder (for Obsidian)</label>
        <input id="f-stories" bind:value={values.stories_dir} placeholder={info.stories_dir_effective} />
        <p class="hint">Leave empty to use {info.stories_dir_effective}.</p>
        <FieldError {errors} name="stories_dir" />
      </fieldset>
      <div class="savebar">
        <button type="submit" class="btn primary" disabled={saving}>{saving ? "Saving…" : "Save settings"}</button>
        {#if status}<p role="status" class:bad={Object.keys(errors).length > 0}>{status}</p>{/if}
      </div>
    </form>
  {/if}
  <PhoneCompanion />
</section>
