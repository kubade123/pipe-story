<script lang="ts">
  import type { SettingsValues } from "../settings-types";
  import FieldError from "./FieldError.svelte";
  import ListArea from "./ListArea.svelte";

  let { values = $bindable(), errors = {} }: { values: SettingsValues; errors?: Record<string, string> } = $props();
</script>

<fieldset class="group">
  <legend>About you</legend>
  <p class="hint">Makes the story personal. Everything here stays in your settings file.</p>
  <div class="grid2">
    <div><label for="p-name">Name</label><input id="p-name" bind:value={values.profile.name} /><FieldError {errors} name="profile.name" /></div>
    <div><label for="p-role">Role</label><input id="p-role" bind:value={values.profile.role} placeholder="data engineer" /><FieldError {errors} name="profile.role" /></div>
    <div><label for="p-city">City</label><input id="p-city" bind:value={values.profile.city} placeholder="Jakarta" /><FieldError {errors} name="profile.city" /></div>
    <div><label for="p-goal">This week's goal</label><input id="p-goal" bind:value={values.profile.weekly_goal} placeholder="ship the partition fix" /><FieldError {errors} name="profile.weekly_goal" /></div>
  </div>
  <label for="p-jokes">Inside jokes (one per line)</label>
  <ListArea id="p-jokes" bind:value={values.profile.inside_jokes} placeholder="nothing named FINAL is ever final" />
  <label for="p-avoid">Topics the story must never mention (one per line)</label>
  <ListArea id="p-avoid" bind:value={values.profile.avoid_topics} placeholder="salary" />
</fieldset>
