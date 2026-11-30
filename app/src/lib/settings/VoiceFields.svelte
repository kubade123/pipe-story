<script lang="ts">
  import type { SettingsValues } from "../settings-types";
  import FieldError from "./FieldError.svelte";

  let { values = $bindable(), errors = {} }: { values: SettingsValues; errors?: Record<string, string> } = $props();
</script>

<fieldset class="group">
  <legend>Voice notes</legend>
  <label for="v-model">Speech model (transcribes on this PC, English and Indonesian)</label>
  <select id="v-model" bind:value={values.voice!.whisper_model}>
    <option value="small">small: 488 MB, recommended</option>
    <option value="base">base: 148 MB</option>
    <option value="tiny">tiny: 78 MB, fastest, rough</option>
  </select>
  <p class="hint">Downloaded once, the first time you record. Audio never leaves this PC.</p>
  <FieldError {errors} name="voice.whisper_model" />
  <label for="v-keep">Keep recordings for (days)</label>
  <input id="v-keep" type="number" min="1" max="3650" bind:value={values.voice!.keep_audio_days} />
  <p class="hint">After that the audio is deleted; the transcript stays in your journal.</p>
  <FieldError {errors} name="voice.keep_audio_days" />
</fieldset>
