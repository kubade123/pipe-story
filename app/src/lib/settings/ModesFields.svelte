<script lang="ts">
  // M7: which day tabs to show and extra sites that count as learning.
  import { untrack } from "svelte";
  import { mt } from "../modes/strings";
  import type { SettingsValues } from "../settings-types";
  import FieldError from "./FieldError.svelte";

  let { values = $bindable(), errors = {} }: { values: SettingsValues; errors?: Record<string, string> } = $props();
  // local copies, written back as one [modes] table (older settings files have none)
  let show = $state(untrack(() => values.modes?.show_balance !== false));
  let sites = $state(untrack(() => (values.modes?.learning_domains ?? []).join("\n")));
  $effect(() => {
    values.modes = { show_balance: show, learning_domains: sites.split(/[\n,]/).map((s) => s.trim()).filter(Boolean) };
  });
</script>

<fieldset class="group">
  <legend>{mt("ui.modes.settings.legend")}</legend>
  <p class="hint">{mt("ui.modes.settings.hint")}</p>
  <label class="toggle" for="m-balance"><input id="m-balance" type="checkbox" bind:checked={show} data-testid="show-balance" /> {mt("ui.modes.settings.balance")}</label>
  <label for="m-sites">{mt("ui.modes.settings.sites")}</label>
  <textarea id="m-sites" rows="3" bind:value={sites} placeholder="wiki.example.com&#10;*.intranet.example"></textarea>
  <p class="hint">{mt("ui.modes.settings.sites_hint")}</p>
  <FieldError {errors} name="modes.learning_domains" />
</fieldset>
