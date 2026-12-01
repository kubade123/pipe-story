<script lang="ts">
  import { applyLanguage, languagePref, openUsageAccess, requestNotifications, setDeviceName, setPaused, unpair, getState, type PhoneState } from "./phone";
  import { detect, LANGS, msg, t, tm, type Msg } from "$shared/i18n.svelte";
  import PhoneUpdate from "./PhoneUpdate.svelte";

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

  <div class="card" data-testid="phone-language">
    <label class="field" for="phonelang">{t("phone.settings.language")}</label>
    <select id="phonelang" bind:value={lang} onchange={() => applyLanguage(lang)}>
      <option value="auto">{t("phone.settings.language_auto", { name: phoneLang })}</option>
      {#each LANGS as l (l.code)}<option value={l.code}>{l.name}</option>{/each}
    </select>
    <p class="hint">{t("phone.settings.language_hint")}</p>
  </div>

  <div class="card">
    <label class="toggle"><span><b>{t("phone.settings.pause")}</b><br /><span class="hint">{t("phone.settings.pause_hint")}</span></span>
      <input type="checkbox" checked={st.paused} onchange={async (e) => onstate(await setPaused(e.currentTarget.checked))} /></label>
  </div>

  <div class="card">
    <b>{t("phone.settings.usage")}</b> <span data-testid="usage-access" data-on={st.usage_access} class={st.usage_access ? "ok" : "err"}>{st.usage_access ? t("ui.common.on") : t("ui.common.off")}</span>
    <p class="hint">{t("phone.settings.usage_hint")}</p>
    <button type="button" class="btn" onclick={() => openUsageAccess()}>{t("phone.settings.usage_open")}</button>
  </div>

  <div class="card">
    <b>{t("phone.settings.notifications")}</b> <span class={st.notifications ? "ok" : "hint"}>{st.notifications ? t("ui.common.on") : t("ui.common.off")}</span>
    <p class="hint">{t("phone.settings.notifications_hint")}</p>
    {#if !st.notifications}<button type="button" class="btn" onclick={notif}>{t("phone.settings.notifications_allow")}</button>{/if}
    {#if note}<p class="hint">{tm(note)}</p>{/if}
  </div>

  <div class="card">
    <label class="field" for="devname">{t("phone.settings.name")}</label>
    <div class="row"><input id="devname" type="text" bind:value={name} style="flex:1" />
      <button type="button" class="btn" onclick={async () => onstate(await setDeviceName(name))}>{t("ui.common.save")}</button></div>
  </div>

  <PhoneUpdate kind="settings" />

  <h2>{t("phone.settings.collected_title")}</h2>
  <ul class="collected hint" data-testid="collected">
    <li><b>{t("phone.settings.collected")}</b> {t("phone.settings.collected_text")}</li>
    <li><b>{t("phone.settings.never")}</b> {t("phone.settings.never_text")}</li>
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
</section>
