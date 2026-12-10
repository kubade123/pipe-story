<script lang="ts">
  // Settings › App › Updates (0.10): automatic checks, channel, Check now, last check,
  // what is available. Saved by itself (updates.json, not pipestory.toml): data-nosave.
  import { fmtDateTime, t, tm } from "../i18n.svelte";
  import { checkNow, installNow, setUpdates, upd } from "../update-state.svelte";
  import { notesFor, noteLines } from "../updates";
  import Row from "./Row.svelte";
  import NoteLine from "../NoteLine.svelte";

  let { page = "settings:app" }: { page?: string } = $props();
  const s = $derived(upd.status);
  const avail = $derived(s?.available ?? null);
</script>

{#if s}
  <div class="sgroup" data-testid="updates" data-nosave>
    <h2>{t("ui.updates.title")}</h2>
    <p class="gd">{t("ui.updates.privacy")}</p>
    <Row label={t("ui.updates.auto")} hint={t("ui.updates.auto_hint")} for="u-auto">
      <span class="switch"><input id="u-auto" type="checkbox" checked={s.auto} onchange={(e) => setUpdates({ auto: e.currentTarget.checked })} /><i></i></span>
    </Row>
    <Row label={t("ui.updates.channel")} hint={t("ui.updates.channel_hint")} for="u-channel">
      <select id="u-channel" value={s.channel} onchange={(e) => setUpdates({ channel: e.currentTarget.value })}>
        <option value="preview">{t("ui.updates.channel_preview")}</option>
        <option value="stable">{t("ui.updates.channel_stable")}</option>
      </select>
    </Row>
    <Row label={t("ui.updates.version", { version: s.current })} hint={s.last_check_utc ? t("ui.updates.last_check", { when: fmtDateTime(s.last_check_utc) }) : t("ui.updates.never_checked")} testid="update-check-row">
      <button type="button" class="btn small" data-action="update-check" disabled={upd.checking || !!upd.progress} onclick={() => checkNow()}>{upd.checking ? t("ui.updates.checking") : t("ui.updates.check_now")}</button>
    </Row>
    <div class="sblock" aria-live="polite" data-testid="update-result">
      {#if avail}
        <div class="notice">
          <p><b>{t("ui.updates.ready", { version: avail.version })}</b></p>
          <ul class="notes">{#each noteLines(notesFor(avail)) as l, i (i)}<li><NoteLine line={l} /></li>{/each}</ul>
          <button type="button" class="btn small primary" data-action="update-install-settings" disabled={!!upd.progress} onclick={() => installNow(page)}>{t("ui.updates.install")}</button>
        </div>
      {:else if s.last_error && s.last_check_utc}
        <p class="notice err" role="alert">{t(`ui.updates.err.${s.last_error.key}`)}</p>
      {:else if s.last_check_utc}
        <p class="hint" data-testid="update-uptodate">{t("ui.updates.uptodate", { version: s.current })}</p>
      {/if}
      {#if !s.auto}<p class="hint" data-testid="update-off">{t("ui.updates.off_note")}</p>{/if}
      {#if upd.error}<p class="notice err" role="alert" data-testid="update-error">{tm(upd.error)}</p>{/if}
    </div>
  </div>
{/if}

<style>
  .notes { margin: 6px 0 10px; padding-left: 18px; }
  .notes li { margin: 2px 0; }
</style>
