<script lang="ts">
  import type { SettingsValues } from "../settings-types";
  import FieldError from "./FieldError.svelte";
  import ListArea from "./ListArea.svelte";

  let { values = $bindable(), errors = {} }: { values: SettingsValues; errors?: Record<string, string> } = $props();
</script>

<fieldset class="group">
  <legend>Privacy</legend>
  <p class="hint">Hidden things are never recorded or stored. One per line; * matches anything.</p>
  <label for="pv-apps">Apps to ignore completely</label>
  <ListArea id="pv-apps" bind:value={values.denylist_apps} placeholder="KeePassXC.exe" />
  <FieldError {errors} name="denylist_apps" />
  <label for="pv-titles">Window titles to hide (words or patterns)</label>
  <ListArea id="pv-titles" bind:value={values.denylist_title_patterns} placeholder="bank" />
  <label for="pv-doms">Websites to ignore</label>
  <ListArea id="pv-doms" bind:value={values.denylist_domains} placeholder="mybank.co.id" />
  <FieldError {errors} name="denylist_domains" />
  <label for="pv-work">Websites that are work (your own products, dashboards, docs)</label>
  <ListArea id="pv-work" bind:value={values.work_allowlist_domains} placeholder="github.com" />
  <p class="hint">Work sites are never cast as "the temptation" and do not count towards rabbit holes.</p>
  <FieldError {errors} name="work_allowlist_domains" />
  <label for="pv-int">Internal host names to mask (company servers)</label>
  <ListArea id="pv-int" bind:value={values.internal_hostnames} placeholder="corp.example.local" />
  <FieldError {errors} name="internal_hostnames" />
</fieldset>
