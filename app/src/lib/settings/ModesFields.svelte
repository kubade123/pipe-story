<script lang="ts">
  // M7: which day tabs to show and extra sites that count as learning.
  import { untrack } from "svelte";
  import { t } from "../i18n.svelte";
  import type { SettingsValues } from "../settings-types";
  import FieldError from "./FieldError.svelte";
  import Picker from "./Picker.svelte";

  let { values = $bindable(), errors = {} }: { values: SettingsValues; errors?: Record<string, string> } = $props();
  // local copies, written back as one [modes] table (older settings files have none)
  let show = $state(untrack(() => values.modes?.show_balance !== false));
  let sites = $state(untrack(() => [...(values.modes?.learning_domains ?? [])]));
  $effect(() => {
    values.modes = { show_balance: show, learning_domains: [...sites] };
  });
</script>

<fieldset class="group">
  <legend>{t("ui.modes.settings.legend")}</legend>
  <p class="hint">{t("ui.modes.settings.hint")}</p>
  <label class="toggle" for="m-balance"><input id="m-balance" type="checkbox" bind:checked={show} data-testid="show-balance" /> {t("ui.modes.settings.balance")}</label>
  <label for="m-sites">{t("ui.modes.settings.sites")}</label>
  <Picker id="m-sites" kind="sites" bind:value={sites} />
  <p class="hint">{t("ui.modes.settings.sites_hint")}</p>
  <FieldError {errors} name="modes.learning_domains" />
</fieldset>
