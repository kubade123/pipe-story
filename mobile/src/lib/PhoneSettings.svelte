<script lang="ts">
  import { applyLanguage, languagePref, askHealth, openHealthSettings, openNotificationAccess, openUsageAccess, setHealth, setMusic, setNudge, requestNotifications, setDeviceName, unpair, getState, type PhoneState } from "./phone";
  import { detect, LANGS, msg, t, tm, type Msg } from "$shared/i18n.svelte";
  import PhoneUpdate from "./PhoneUpdate.svelte";
  import PausePanel from "./PausePanel.svelte";
  import QuickSettings from "./QuickSettings.svelte";

  let { state: st, onstate }: { state: PhoneState; onstate: (s: PhoneState) => void } = $props();
  let name = $state("");
  let note: Msg | string = $state("");
  let lang = $state(languagePref());
  const phoneLang = LANGS.find((l) => l.code === detect())?.name ?? "";
  $effect(() => { name = st.device_name; });

  async function doUnpair() {
    if (!confirm(t("phone.settings.unpair_confirm", { name: st.pc_name ?? "" }))) return;
    onstate(await unpair());
  }
  async function notif() {
    const r = await requestNotifications();
    note = r.notifications ? "" : msg("phone.settings.notif_off");
    onstate(await getState());
  }
</script>

<section class="screen" data-screen="settings" aria-label={t("ui.app.settings")}>
  <h1>{t("ui.app.settings")}</h1>

  <details class="sec" data-section="general" open>
    <summary>{t("phone.settings.sec_general")}</summary>
  <div class="card" data-testid="phone-language">
    <label class="field" for="phonelang">{t("phone.settings.language")}</label>
    <select id="phonelang" bind:value={lang} onchange={() => applyLanguage(lang)}>
      <option value="auto">{t("phone.settings.language_auto", { name: phoneLang })}</option>
      {#each LANGS as l (l.code)}<option value={l.code}>{l.name}</option>{/each}
    </select>
    <p class="hint">{t("phone.settings.language_hint")}</p>
  </div>


  <div class="card">
    <label class="field" for="devname">{t("phone.settings.name")}</label>
    <div class="row"><input id="devname" type="text" bind:value={name} style="flex:1" />
      <button type="button" class="btn" onclick={async () => onstate(await setDeviceName(name))}>{t("ui.common.save")}</button></div>
  </div>

  </details>
  <details class="sec" data-section="tracking" open>
    <summary>{t("phone.settings.sec_tracking")}</summary>
  <PausePanel state={st} {onstate} />
  <div class="card">
    <b>{t("phone.settings.usage")}</b> <span data-testid="usage-access" data-on={st.usage_access} class={st.usage_access ? "ok" : "err"}>{st.usage_access ? t("ui.common.on") : t("ui.common.off")}</span>
    <p class="hint">{t("phone.settings.usage_hint")}</p>
    <button type="button" class="btn" onclick={() => openUsageAccess()}>{t("phone.settings.usage_open")}</button>
  </div>

  <div class="card" data-testid="phone-music">
    <label class="toggle"><span><b>{t("phone.music.title")}</b><br /><span class="hint">{t("phone.music.hint")}</span></span>
      <input type="checkbox" checked={!!st.music} data-testid="music-toggle" onchange={async (e) => onstate(await setMusic(e.currentTarget.checked))} /></label>
    {#if st.music}
      <p><b>{t("phone.music.access")}</b> <span data-testid="music-access" data-on={!!st.music_access} class={st.music_access ? "ok" : "err"}>{st.music_access ? t("ui.common.on") : t("ui.common.off")}</span></p>
      <p class="hint">{t("phone.music.access_why")}</p>
      {#if !st.music_access}<button type="button" class="btn" data-action="music-access" onclick={async () => { await openNotificationAccess(); onstate(await getState()); }}>{t("phone.music.access_open")}</button>{/if}
      {#if st.pc_music === false}<p class="hint err" data-testid="music-pc-off">{t("phone.music.pc_off")}</p>{/if}
      {#if st.queued_songs}<p class="hint">{t("phone.music.queued", { count: st.queued_songs })}</p>{/if}
    {/if}
  </div>

  {#if st.health_status}
  <div class="card" data-testid="phone-health">
    {#if st.health_status === "absent"}
      <b>{t("phone.health.title")}</b>
      <p class="hint" data-testid="health-absent">{t("phone.health.absent")}</p>
    {:else}
      <label class="toggle"><span><b>{t("phone.health.title")}</b><br /><span class="hint">{t("phone.health.hint")}</span></span>
        <input type="checkbox" checked={!!st.health} data-testid="health-toggle" onchange={async (e) => onstate(await setHealth(e.currentTarget.checked))} /></label>
      {#if st.health}
        <p><b>{t("phone.health.access")}</b> <span data-testid="health-access" data-on={!!st.health_access} class={st.health_access ? "ok" : "err"}>{st.health_access ? t("ui.common.on") : t("ui.common.off")}</span></p>
        <p class="hint">{t("phone.health.why")}</p>
        {#if !st.health_access}
          <div style="display:flex;flex-wrap:wrap;gap:8px">
            <button type="button" class="btn" data-action="health-access" onclick={async () => onstate(await askHealth())}>{t("phone.health.allow")}</button>
            <button type="button" class="btn" onclick={() => openHealthSettings()}>{t("phone.health.open")}</button>
          </div>
        {:else if !st.health_background}
          <p class="hint">{t("phone.health.foreground_only")}</p>
        {/if}
        {#if st.pc_health === false}<p class="hint err" data-testid="health-pc-off">{t("phone.health.pc_off")}</p>{/if}
      {/if}
    {/if}
  </div>
  {/if}

  </details>
  <details class="sec" data-section="notify">
    <summary>{t("phone.settings.sec_notify")}</summary>
  <div class="card">
    <b>{t("phone.settings.notifications")}</b> <span class={st.notifications ? "ok" : "hint"}>{st.notifications ? t("ui.common.on") : t("ui.common.off")}</span>
    <p class="hint">{t("phone.settings.notifications_hint")}</p>
    {#if !st.notifications}<button type="button" class="btn" onclick={notif}>{t("phone.settings.notifications_allow")}</button>{/if}
    {#if note}<p class="hint">{tm(note)}</p>{/if}
  </div>

  <div class="card" data-testid="phone-nudge">
    <label class="toggle"><span><b>{t("phone.settings.nudge")}</b><br /><span class="hint">{t("phone.settings.nudge_hint")}</span></span>
      <input type="checkbox" checked={st.nudge !== false} data-testid="nudge-toggle" onchange={async (e) => onstate(await setNudge(e.currentTarget.checked, st.nudge_time ?? "21:00"))} /></label>
    {#if st.nudge !== false}
      <label class="field" for="nudgetime">{t("phone.settings.nudge_at")}</label>
      <input id="nudgetime" type="time" value={st.nudge_time ?? "21:00"} data-testid="nudge-time"
        onchange={async (e) => { if (e.currentTarget.value) onstate(await setNudge(true, e.currentTarget.value)); }} />
      <p class="hint">{t("phone.settings.nudge_time_hint")}</p>
      {#if !st.notifications}<p class="hint">{t("phone.settings.notifications_hint")}</p>{/if}
    {/if}
  </div>

  <QuickSettings state={st} {onstate} />
  </details>
  <details class="sec" data-section="updates">
    <summary>{t("phone.settings.sec_updates")}</summary>
  <PhoneUpdate kind="settings" />
  </details>
  <details class="sec" data-section="about">
    <summary>{t("phone.settings.sec_about")}</summary>
  <h2>{t("phone.settings.collected_title")}</h2>
  <ul class="collected hint" data-testid="collected">
    <li><b>{t("phone.settings.collected")}</b> {t("phone.settings.collected_text")} {t("phone.settings.music_collected")} {t("phone.settings.health_collected")}</li>
    <li><b>{t("phone.settings.never")}</b> {t("phone.settings.never_text")}</li>
    <li>{t("phone.settings.moments_collected")}</li>
    <li>{t("phone.settings.mic_camera")}</li>
    <li>{t("phone.settings.only_pc")}</li>
  </ul>

  <div class="card">
    <dl class="kv">
      <dt>{t("phone.settings.paired_with")}</dt><dd>{st.pc_name} ({st.pc_address})</dd>
      <dt>{t("phone.settings.certificate")}</dt><dd><code>{st.pin?.slice(0, 16)}…</code></dd>
      <dt>{t("phone.settings.phone_id")}</dt><dd><code>{st.device_id}</code></dd>
      <dt>{t("phone.settings.app")}</dt><dd>{st.version}{st.debug ? ` (${t("phone.settings.debug")})` : ""}</dd>
    </dl>
    <button type="button" class="btn danger block" data-action="unpair" onclick={doUnpair}>{t("phone.settings.unpair")}</button>
  </div>
  </details>
</section>

<style>
  .sec { border-bottom: 1px solid var(--rule); }
  .sec > summary { display: flex; align-items: center; justify-content: space-between; min-height: 52px; cursor: pointer; list-style: none; font-size: 19px; font-weight: 600; }
  .sec > summary::-webkit-details-marker { display: none; }
  .sec > summary::after { content: "›"; font-size: 24px; color: var(--ink-3); transition: transform .15s; }
  .sec[open] > summary::after { transform: rotate(90deg); }
  .sec :global(h2) { font-size: 16px; margin: 12px 0 6px; }
</style>
