<script lang="ts">
  import type { SettingsValues } from "../settings-types";
  import FieldError from "./FieldError.svelte";
  import ListArea from "./ListArea.svelte";
  import { t } from "../i18n.svelte";

  let { values = $bindable(), errors = {} }: { values: SettingsValues; errors?: Record<string, string> } = $props();
</script>

<fieldset class="group">
  <legend>{t("ui.settings.privacy.legend")}</legend>
  <p class="hint">{t("ui.settings.privacy.hint")}</p>
  <label for="pv-apps">{t("ui.settings.privacy.apps")}</label>
  <ListArea id="pv-apps" bind:value={values.denylist_apps} placeholder="KeePassXC.exe" />
  <FieldError {errors} name="denylist_apps" />
  <label for="pv-titles">{t("ui.settings.privacy.titles")}</label>
  <ListArea id="pv-titles" bind:value={values.denylist_title_patterns} placeholder="bank" />
  <label for="pv-doms">{t("ui.settings.privacy.domains")}</label>
  <ListArea id="pv-doms" bind:value={values.denylist_domains} placeholder="mybank.co.id" />
  <FieldError {errors} name="denylist_domains" />
  <label for="pv-work">{t("ui.settings.privacy.work")}</label>
  <ListArea id="pv-work" bind:value={values.work_allowlist_domains} placeholder="github.com" />
  <p class="hint">{t("ui.settings.privacy.work_hint")}</p>
  <FieldError {errors} name="work_allowlist_domains" />
  <label for="pv-int">{t("ui.settings.privacy.internal")}</label>
  <ListArea id="pv-int" bind:value={values.internal_hostnames} placeholder="corp.example.local" />
  <FieldError {errors} name="internal_hostnames" />
</fieldset>
