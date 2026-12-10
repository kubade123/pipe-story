<script lang="ts">
  // Settings > App: show or hide the Home "where you left off" card (on by default; per PC).
  import Row from "./settings/Row.svelte";
  import { t } from "./i18n.svelte";
  import { resumePrefs, setResumeOn } from "./resume.svelte";
</script>

<Row label={t("ui.lastseen.toggle")} hint={t("ui.lastseen.toggle_hint")} for="a-resume" testid="resume-toggle">
  <span class="switch"><input id="a-resume" type="checkbox" checked={resumePrefs.on} onchange={(e) => setResumeOn(e.currentTarget.checked)} data-nosave /><i></i></span>
</Row>
