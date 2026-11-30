<script lang="ts">
  import type { SettingsValues } from "../settings-types";
  import FieldError from "./FieldError.svelte";
  import ListArea from "./ListArea.svelte";

  let { values = $bindable(), errors = {} }: { values: SettingsValues; errors?: Record<string, string> } = $props();
</script>

<fieldset class="group">
  <legend>Screenshots (optional)</legend>
  <label class="toggle" for="s-on">
    <input id="s-on" type="checkbox" bind:checked={values.screenshots!.enabled} />
    Take screenshots of the window in front at story moments
  </label>
  <p class="hint">Off by default. Only the active window, only at moments (a new file, a rabbit hole, the middle of a long focus, late nights), at most a few hundred a day. Never: password managers, banking, messaging, incognito/InPrivate windows, the lock screen, and anything below. Text that looks private (emails, phone numbers, keys, passwords) is blurred on this PC before saving; a shot that is mostly private is dropped. 3–6 photos per episode are kept, the rest deleted. Screenshots never leave this PC and are never sent to any AI.</p>
  <label class="toggle" for="s-pol">
    <input id="s-pol" type="checkbox" bind:checked={values.screenshots!.polaroid_filter} />
    Polaroid look (light blur and grain)
  </label>
  <label for="s-apps">Never screenshot these apps</label>
  <ListArea id="s-apps" bind:value={values.screenshots!.exclude_apps} placeholder="Excel.exe" />
  <label for="s-titles">Never screenshot windows whose title contains</label>
  <ListArea id="s-titles" bind:value={values.screenshots!.exclude_title_patterns} placeholder="salary" />
  <label for="s-ocr">Text read from screenshots may help the storyteller write captions</label>
  <select id="s-ocr" bind:value={values.screenshots!.ocr_to_storyteller}>
    <option value="local_only">only with a storyteller on this PC (recommended)</option>
    <option value="allowed">also with a cloud storyteller (scrubbed text only)</option>
    <option value="never">never</option>
  </select>
  <FieldError {errors} name="screenshots.ocr_to_storyteller" />
  <label for="s-max">At most per day</label>
  <input id="s-max" type="number" min="1" max="500" bind:value={values.screenshots!.max_per_day} />
  <FieldError {errors} name="screenshots.max_per_day" />
</fieldset>
