<script lang="ts">
  import { onMount, untrack } from "svelte";
  import { collector, configSave, configShow } from "./api";
  import type { CollectorState, ConfigShow, SettingsValues } from "./settings-types";
  import { msg, t, tm, type Msg } from "./i18n.svelte";
  import LanguageFields from "./settings/LanguageFields.svelte";
  import PrivacyFields from "./settings/PrivacyFields.svelte";
  import ProfileFields from "./settings/ProfileFields.svelte";
  import StorytellerFields from "./settings/StorytellerFields.svelte";
  import Restore from "./settings/Restore.svelte";

  // `initial`: the settings App.svelte already loaded to decide on the wizard, so step 1
  // shows its choices at once instead of waiting for a second sidecar call.
  // `onlanguage`: the language chosen on step 1 applies at once (the rest of the wizard follows it)
  let { ondone, initial = null, onlanguage }: { ondone: () => void; initial?: ConfigShow | null; onlanguage?: (pref: string) => void } = $props();

  const STEPS = $derived([t("ui.wizard.step_storyteller"), t("ui.wizard.step_you"), t("ui.wizard.step_privacy"), t("ui.wizard.step_start")]);
  const STEP_COUNT = 4;
  const FIELD_STEP = (k: string) => (k.startsWith("llm.") || k.startsWith("language.") ? 0 : k.startsWith("profile.") ? 1 : 2);

  let step = $state(0);
  const first = untrack(() => initial); // a copy taken once: the wizard edits its own values
  let info: ConfigShow | null = $state(first);
  let values: SettingsValues | null = $state(first ? ($state.snapshot(first.values) as SettingsValues) : null);
  let errors: Record<string, string> = $state({});
  let col: CollectorState | null = $state(null);
  let note: Msg | string = $state("");
  // "Restore from Google Drive" instead of a new journal (docs/RELAY.md §7.1)
  let restoring = $state(false);

  onMount(async () => {
    try {
      if (!info) {
        info = await configShow();
        values = $state.snapshot(info.values) as SettingsValues;
      }
    } catch (e) {
      note = String(e);
    }
    // only step 4 needs the recorder state; it shows "checking" until this answers
    col = await collector("status").catch(() => null);
  });

  async function save(): Promise<boolean> {
    if (!values) return false;
    const r = await configSave($state.snapshot(values) as SettingsValues);
    errors = r.errors ?? {};
    if (!r.ok) {
      step = Math.min(...Object.keys(errors).map(FIELD_STEP));
      note = msg("ui.wizard.fix_field");
    }
    return r.ok;
  }

  async function next() {
    note = "";
    if (step < STEP_COUNT - 1) {
      if (step === STEP_COUNT - 2 && !(await save())) return;
      step += 1;
    }
  }

  async function start() {
    col = await collector("start");
    if (!col.running) note = msg("ui.health.collector_not_started", { log: col.log });
  }

  async function finish() {
    if (await save()) ondone();
  }
</script>

<section class="col page wizard" aria-label={t("ui.wizard.aria")}>
  <p class="eyebrow">{t("ui.wizard.welcome", { step: step + 1, total: STEP_COUNT })}</p>
  <h1 class="page-title">{STEPS[step]}</h1>
  <ol class="steps" aria-label={t("ui.wizard.steps")}>
    {#each STEPS as s, i (s)}<li class:current={i === step} class:done={i < step}>{s}</li>{/each}
  </ol>

  {#if !(values && info)}
    <p class="hint" role="status" data-testid="wizard-loading">{t("ui.wizard.loading")}</p>
  {:else if restoring}
    <Restore onclose={() => (restoring = false)} />
  {:else}
    {#if step === 0}
      <p class="notice restore-offer">
        {t("ui.restore.wizard_offer")}
        <button type="button" class="btn" data-action="wizard-restore" onclick={() => (restoring = true)}>{t("ui.restore.open")}</button>
      </p>
      <LanguageFields bind:values {info} {errors} onchange={(v) => onlanguage?.(v)} />
      <p>{t("ui.wizard.who")}</p>
      <StorytellerFields bind:llm={values.llm} {info} {errors} />
    {:else if step === 1}
      <ProfileFields bind:values {errors} />
    {:else if step === 2}
      <PrivacyFields bind:values {errors} />
    {:else}
      <p>{t("ui.wizard.records")}</p>
      <div class="row">
        {#if col?.running}
          <p class="ok-text" role="status">✓ {t("ui.wizard.running")}</p>
        {:else if col === null}
          <button type="button" class="btn primary" disabled>{t("ui.wizard.checking")}</button>
        {:else}
          <button type="button" class="btn primary" data-action="start-recording" onclick={start}>{t("ui.wizard.step_start")}</button>
        {/if}
      </div>
      <p class="hint">{t("ui.wizard.tray_hint")}</p>
      <p class="hint">{t("ui.wizard.sooner")}</p>
    {/if}
  {/if}
  {#if note}<p class="notice err" role="alert">{tm(note)}</p>{/if}

  {#if !restoring}
    <div class="savebar">
      {#if step > 0}<button type="button" class="btn" data-action="back" onclick={() => (step -= 1)}>{t("ui.common.back")}</button>{/if}
      {#if step < STEP_COUNT - 1}
        <button type="button" class="btn primary" data-action="next" onclick={next}>{t("ui.common.next")}</button>
      {:else}
        <button type="button" class="btn primary" data-action="finish" onclick={finish}>{t("ui.common.finish")}</button>
      {/if}
    </div>
  {/if}
</section>
