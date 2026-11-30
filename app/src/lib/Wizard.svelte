<script lang="ts">
  import { onMount, untrack } from "svelte";
  import { collector, configSave, configShow } from "./api";
  import type { CollectorState, ConfigShow, SettingsValues } from "./settings-types";
  import PrivacyFields from "./settings/PrivacyFields.svelte";
  import ProfileFields from "./settings/ProfileFields.svelte";
  import StorytellerFields from "./settings/StorytellerFields.svelte";

  // `initial`: the settings App.svelte already loaded to decide on the wizard, so step 1
  // shows its choices at once instead of waiting for a second sidecar call.
  let { ondone, initial = null }: { ondone: () => void; initial?: ConfigShow | null } = $props();

  const STEPS = ["Storyteller", "About you", "Privacy", "Start recording"];
  const FIELD_STEP = (k: string) => (k.startsWith("llm.") ? 0 : k.startsWith("profile.") ? 1 : 2);

  let step = $state(0);
  const first = untrack(() => initial); // a copy taken once: the wizard edits its own values
  let info: ConfigShow | null = $state(first);
  let values: SettingsValues | null = $state(first ? ($state.snapshot(first.values) as SettingsValues) : null);
  let errors: Record<string, string> = $state({});
  let col: CollectorState | null = $state(null);
  let msg = $state("");

  onMount(async () => {
    try {
      if (!info) {
        info = await configShow();
        values = $state.snapshot(info.values) as SettingsValues;
      }
    } catch (e) {
      msg = String(e);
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
      msg = "Please fix the marked field.";
    }
    return r.ok;
  }

  async function next() {
    msg = "";
    if (step < STEPS.length - 1) {
      if (step === STEPS.length - 2 && !(await save())) return;
      step += 1;
    }
  }

  async function start() {
    col = await collector("start");
    if (!col.running) msg = `The collector did not start. Its log: ${col.log}`;
  }

  async function finish() {
    if (await save()) ondone();
  }
</script>

<section class="col page wizard" aria-label="First-time setup">
  <p class="eyebrow">Welcome to PipeStory · step {step + 1} of {STEPS.length}</p>
  <h1 class="page-title">{STEPS[step]}</h1>
  <ol class="steps" aria-label="Setup steps">
    {#each STEPS as s, i (s)}<li class:current={i === step} class:done={i < step}>{s}</li>{/each}
  </ol>

  {#if !(values && info)}
    <p class="hint" role="status" data-testid="wizard-loading">Loading your settings…</p>
  {:else}
    {#if step === 0}
      <p>Who writes your episodes? You can change this any time in Settings.</p>
      <StorytellerFields bind:llm={values.llm} {info} {errors} />
    {:else if step === 1}
      <ProfileFields bind:values {errors} />
    {:else if step === 2}
      <PrivacyFields bind:values {errors} />
    {:else}
      <p>PipeStory records which app is in front, every few seconds, and nothing else: no keystrokes, no screenshots. It runs in the background, also when this window is closed.</p>
      <div class="row">
        {#if col?.running}
          <p class="ok-text" role="status">✓ Recording is running.</p>
        {:else if col === null}
          <button type="button" class="btn primary" disabled>Checking the recorder…</button>
        {:else}
          <button type="button" class="btn primary" onclick={start}>Start recording</button>
        {/if}
      </div>
      <p class="hint">PipeStory starts with Windows and lives in the tray (closing the window keeps it there). Every morning at 08:30 it writes yesterday's episode and shows a notification. Both can be changed in Settings.</p>
      <p class="hint">Want one sooner? After a few hours of normal use, open Health and press "Build today's episode".</p>
    {/if}
  {/if}
  {#if msg}<p class="notice err" role="alert">{msg}</p>{/if}

  <div class="savebar">
    {#if step > 0}<button type="button" class="btn" onclick={() => (step -= 1)}>Back</button>{/if}
    {#if step < STEPS.length - 1}
      <button type="button" class="btn primary" onclick={next}>Next</button>
    {:else}
      <button type="button" class="btn primary" onclick={finish}>Finish</button>
    {/if}
  </div>
</section>
