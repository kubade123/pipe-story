<script lang="ts">
  // 0.15 Settings › Music: the episode's soundtrack. Every choice is the owner's: this
  // PC (on by default), the phone (off by default; finished on the phone, which asks for
  // notification access), what counts as music, and how it shows in the episode.
  import { t } from "../i18n.svelte";
  import type { SettingsValues } from "../settings-types";
  import ListArea from "./ListArea.svelte";
  import Row from "./Row.svelte";
  import SubPage from "./SubPage.svelte";

  let { values = $bindable(), errors = {}, crumb = "", onclose }: { values: SettingsValues; errors?: Record<string, string>; crumb?: string; onclose?: () => void } = $props();
  const count = (n: number) => t("ui.settings.items", { count: n });
</script>

<div class="sgroup" data-testid="music-settings">
  <h2>{t("ui.music.legend")}</h2>
  <p class="gd">{t("ui.music.hint")}</p>
  <Row label={t("ui.music.pc")} hint={t("ui.music.pc_hint")} for="mu-pc">
    <span class="switch"><input id="mu-pc" type="checkbox" bind:checked={values.music!.pc} /><i></i></span>
  </Row>
  <Row label={t("ui.music.phone")} hint={t("ui.music.phone_hint")} for="mu-phone">
    <span class="switch"><input id="mu-phone" type="checkbox" bind:checked={values.music!.phone} /><i></i></span>
  </Row>
  {#if values.music!.phone}
    <div class="sblock"><p class="notice" data-testid="music-phone-steps">{t("ui.music.phone_steps")}</p></div>
  {/if}
</div>
<div class="sgroup">
  <h2>{t("ui.music.counts")}</h2>
  <Row label={t("ui.music.counts")} hint={t("ui.music.counts_hint")} for="mu-counts" field="music.counts" {values} {errors} wide>
    <select id="mu-counts" bind:value={values.music!.counts}>
      <option value="music">{t("ui.music.counts_music")}</option>
      <option value="everything">{t("ui.music.counts_everything")}</option>
    </select>
  </Row>
  <SubPage id="mu-channels" {crumb} label={t("ui.music.overrides")} hint={t("ui.music.overrides_hint")}
    value={count(values.music!.always_channels.length + values.music!.never_channels.length)} {onclose}>
    <label for="mu-always">{t("ui.music.always")}</label>
    <ListArea id="mu-always" bind:value={values.music!.always_channels} placeholder={t("ui.common.eg", { x: "Lofi Girl" })} rows={4} />
    <label for="mu-never">{t("ui.music.never")}</label>
    <ListArea id="mu-never" bind:value={values.music!.never_channels} placeholder={t("ui.common.eg", { x: "Tech Talks" })} rows={4} />
  </SubPage>
</div>
<div class="sgroup">
  <h2>{t("ui.music.show")}</h2>
  <Row label={t("ui.music.show")} hint={t("ui.music.show_hint")} for="mu-show" field="music.show" {values} {errors} wide>
    <select id="mu-show" bind:value={values.music!.show}>
      <option value="story">{t("ui.music.show_story")}</option>
      <option value="list">{t("ui.music.show_list")}</option>
      <option value="off">{t("ui.music.show_off")}</option>
    </select>
  </Row>
  <p class="gd">{t("ui.music.leaves")}</p>
</div>
