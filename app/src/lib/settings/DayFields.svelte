<script lang="ts">
  import type { SettingsValues } from "../settings-types";
  import FieldError from "./FieldError.svelte";

  let { values = $bindable(), errors = {} }: { values: SettingsValues; errors?: Record<string, string> } = $props();
</script>

<fieldset class="group">
  <legend>Day and narrator</legend>
  <div class="grid2">
    <div>
      <label for="d-start">A day starts at</label>
      <input id="d-start" type="time" bind:value={values.day_start} />
      <p class="hint">Late nights before this time belong to the day before.</p>
      <FieldError {errors} name="day_start" />
    </div>
    <div>
      <label for="d-tz">Time zone</label>
      <input id="d-tz" list="tz-list" bind:value={values.timezone} />
      <datalist id="tz-list"><option value="system"></option><option value="+07:00"></option><option value="+08:00"></option><option value="+09:00"></option><option value="UTC"></option></datalist>
      <p class="hint">"system" follows Windows; or an offset like +07:00 (Jakarta).</p>
      <FieldError {errors} name="timezone" />
    </div>
    <div>
      <label for="d-voice">Default narrator voice</label>
      <select id="d-voice" bind:value={values.narrator.default_voice}>
        <option value="roast">Roast (affectionate teasing)</option>
        <option value="coach">Coach (encouraging)</option>
        <option value="noir">Noir (detective story)</option>
      </select>
      <FieldError {errors} name="narrator.default_voice" />
    </div>
  </div>
</fieldset>
