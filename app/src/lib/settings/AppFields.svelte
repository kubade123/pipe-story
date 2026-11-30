<script lang="ts">
  import type { SettingsValues } from "../settings-types";
  import FieldError from "./FieldError.svelte";

  let { values = $bindable(), errors = {} }: { values: SettingsValues; errors?: Record<string, string> } = $props();
  values.app ??= { autostart: true, morning_time: "08:30" };
</script>

<fieldset class="group">
  <legend>App</legend>
  <label class="toggle" for="a-autostart">
    <input id="a-autostart" type="checkbox" bind:checked={values.app!.autostart} />
    Start PipeStory with Windows (in the tray, no window)
  </label>
  <p class="hint">Recording and the morning episode need PipeStory running. Closing the window keeps it in the tray; Quit is in the tray menu.</p>
  <label for="a-morning">Build yesterday's episode at</label>
  <input id="a-morning" type="time" bind:value={values.app!.morning_time} />
  <p class="hint">Or as soon as you log on, unlock or wake the PC after that time. A Windows scheduled task does it if the app is not running.</p>
  <FieldError {errors} name="app.morning_time" />
</fieldset>
