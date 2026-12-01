<script lang="ts">
  // 0.9 updates on the phone: `banner` (every screen, while an update is known) and
  // `settings` (Settings card: automatic checks, channel, Check now).
  import { ago, errText } from "./phone";
  import { busy, pct } from "./updates";
  import { checkPhoneNow, downloadPhoneUpdate, installPhoneUpdate, laterPhone, openUnknownSources, phoneNotes, pu, setPhoneUpdates } from "./update-state.svelte";
  import { t } from "$shared/i18n.svelte";
  import NoteLine from "$shared/NoteLine.svelte";

  let { kind }: { kind: "banner" | "settings" } = $props();
  const s = $derived(pu.s);
  const v = $derived(s?.available ?? null);
  const show = $derived(!!v && (busy(s) || s?.stage === "needs_permission" || s?.stage === "error" || (!s?.snoozed && !pu.hidden)));
</script>

{#snippet progress()}
  {#if s && v}
    {#if s.stage === "downloading"}
      <p data-testid="update-stage" data-stage="downloading">{t("phone.updates.downloading", { percent: pct(s) })}</p>
      <div class="ubar" role="progressbar" aria-valuenow={pct(s)} aria-valuemin={0} aria-valuemax={100}><i style="width:{pct(s)}%"></i></div>
    {:else if s.stage === "verifying"}
      <p data-testid="update-stage" data-stage="verifying">{t("phone.updates.verifying")}</p>
    {:else if s.stage === "verified" || s.stage === "installing"}
      <p class="ok" data-testid="update-stage" data-stage={s.stage}>{t("phone.updates.verified")}</p>
      <p class="hint">{t("phone.updates.install_prompt")}</p>
    {:else if s.stage === "needs_permission"}
      <div data-testid="update-permission">
        <p class="ok">{t("phone.updates.verified")}</p>
        <p><b>{t("phone.updates.unknown_title")}</b></p>
        <p class="hint">{t("phone.updates.unknown_text")}</p>
        <div class="row">
          <button type="button" class="btn primary" data-action="update-unknown-sources" onclick={() => openUnknownSources()}>{t("phone.updates.unknown_open")}</button>
          <button type="button" class="btn" data-action="update-install-again" onclick={() => installPhoneUpdate()}>{t("phone.updates.download")}</button>
        </div>
      </div>
    {/if}
    {#if s.stage === "error" && s.error}<p class="err" role="alert" data-testid="update-error">{errText(s.error)}</p>{/if}
  {/if}
  {#if pu.error}<p class="err" role="alert" data-testid="update-error">{pu.error}</p>{/if}
{/snippet}

{#if kind === "banner"}
  {#if show && v && s}
    <div class="screen"><div class="card upcard" data-testid="update-banner">
      <p><b>{t("phone.updates.available", { version: v.version })}</b></p>
      {#if !busy(s) && s.stage !== "needs_permission"}
        <div class="row">
          <button type="button" class="btn primary" data-action="update-download" onclick={() => downloadPhoneUpdate()}>{t("phone.updates.download")}</button>
          <button type="button" class="btn" data-action="update-notes" aria-expanded={pu.notes} onclick={() => (pu.notes = !pu.notes)}>{t("phone.updates.whats_new")}</button>
          <button type="button" class="btn" data-action="update-later" onclick={() => laterPhone()}>{t("phone.updates.later")}</button>
        </div>
      {/if}
      {#if pu.notes}
        <ul class="unotes" data-testid="update-notes">{#each phoneNotes(s) as l, i (i)}<li><NoteLine line={l} /></li>{/each}</ul>
        <p class="hint">{t("phone.updates.keeps")}</p>
      {/if}
      {@render progress()}
    </div></div>
  {/if}
{:else if s}
  <div class="card" data-testid="phone-updates">
    <b>{t("phone.updates.title")}</b>
    <p class="hint">{t("phone.updates.privacy")}</p>
    <label class="toggle"><span><b>{t("phone.updates.auto")}</b><br /><span class="hint">{t("phone.updates.auto_hint")}</span></span>
      <input id="upd-auto" type="checkbox" checked={s.auto} onchange={(e) => setPhoneUpdates({ auto: e.currentTarget.checked })} /></label>
    <label class="field" for="upd-channel">{t("phone.updates.channel")}</label>
    <select id="upd-channel" value={s.channel} onchange={(e) => setPhoneUpdates({ channel: e.currentTarget.value })}>
      <option value="preview">{t("phone.updates.channel_preview")}</option>
      <option value="stable">{t("phone.updates.channel_stable")}</option>
    </select>
    <p class="hint">{t("phone.updates.version", { version: s.current })} · {s.last_check_utc ? t("phone.updates.last_check", { when: ago(s.last_check_utc) }) : t("phone.updates.never_checked")}</p>
    {#if v}
      <p data-testid="update-available"><b>{t("phone.updates.available", { version: v.version })}</b></p>
      <ul class="unotes">{#each phoneNotes(s) as l, i (i)}<li><NoteLine line={l} /></li>{/each}</ul>
      {#if !busy(s) && s.stage !== "needs_permission"}<button type="button" class="btn primary block" data-action="update-download-settings" onclick={() => downloadPhoneUpdate()}>{t("phone.updates.download")}</button>{/if}
      {@render progress()}
    {:else if s.last_error}
      <p class="err" role="alert">{t(`phone.updates.err.${s.last_error}`)}</p>
    {:else if s.last_check_utc}
      <p class="hint" data-testid="update-uptodate">{t("phone.updates.uptodate", { version: s.current })}</p>
    {/if}
    <button type="button" class="btn block" data-action="update-check" disabled={pu.checking || busy(s)} onclick={() => checkPhoneNow()}>{pu.checking ? t("phone.updates.checking") : t("phone.updates.check_now")}</button>
  </div>
{/if}

<style>
  .upcard { border-color: var(--rail); background: var(--accent-soft); }
  .row { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 8px; }
  .unotes { margin: 6px 0; padding-left: 18px; }
  .ubar { height: 4px; background: var(--rule); border-radius: 4px; overflow: hidden; margin-top: 6px; }
  .ubar i { display: block; height: 100%; background: var(--rail); }
  .ok { color: var(--ok, inherit); }
</style>
