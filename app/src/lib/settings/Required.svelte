<script lang="ts">
  // "Required" next to a label, only when the current choices make the field mandatory.
  import { t } from "../i18n.svelte";
  import type { SettingsValues } from "../settings-types";
  import { isRequired } from "./validation";

  let { field, values }: { field: string; values: SettingsValues } = $props();
</script>

{#if isRequired(field, values)}<span class="req" data-required={field}>{t("ui.settings.required")}</span>{/if}
