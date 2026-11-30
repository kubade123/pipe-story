<script lang="ts">
  import { openUsageAccess, requestNotifications, setDeviceName, setPaused, unpair, getState, type PhoneState } from "./phone";

  let { state: st, onstate }: { state: PhoneState; onstate: (s: PhoneState) => void } = $props();
  let name = $state("");
  let msg = $state("");
  $effect(() => { name = st.device_name; });

  async function doUnpair() {
    if (!confirm(`Unpair from ${st.pc_name}? This phone stops syncing until you pair again.`)) return;
    onstate(await unpair());
  }
  async function notif() {
    const r = await requestNotifications();
    msg = r.notifications ? "" : "Notifications stay off. You can change this in Android settings.";
    onstate(await getState());
  }
</script>

<section class="screen" data-screen="settings" aria-label="Settings">
  <h1>Settings</h1>

  <div class="card">
    <label class="toggle"><span><b>Pause phone tracking</b><br /><span class="hint">While paused nothing is read, not even later.</span></span>
      <input type="checkbox" checked={st.paused} onchange={async (e) => onstate(await setPaused(e.currentTarget.checked))} /></label>
  </div>

  <div class="card">
    <b>Usage Access</b> <span data-testid="usage-access" class={st.usage_access ? "ok" : "err"}>{st.usage_access ? "on" : "off"}</span>
    <p class="hint">Lets PipeStory see which app was open and for how long. Turn it on or off in Android settings.</p>
    <button type="button" class="btn" onclick={() => openUsageAccess()}>Open Usage Access settings</button>
  </div>

  <div class="card">
    <b>Notifications</b> <span class={st.notifications ? "ok" : "hint"}>{st.notifications ? "on" : "off"}</span>
    <p class="hint">Optional: only to tell you a new episode is ready.</p>
    {#if !st.notifications}<button type="button" class="btn" onclick={notif}>Allow notifications</button>{/if}
    {#if msg}<p class="hint">{msg}</p>{/if}
  </div>

  <div class="card">
    <label class="field" for="devname">This phone's name on the PC</label>
    <div class="row"><input id="devname" type="text" bind:value={name} style="flex:1" />
      <button type="button" class="btn" onclick={async () => onstate(await setDeviceName(name))}>Save</button></div>
  </div>

  <h2>What is collected</h2>
  <ul class="collected hint" data-testid="collected">
    <li><b>Collected:</b> which app was in front and when (app name and times), your notes when you save them.</li>
    <li><b>Never collected:</b> notification or message content, what you type, web pages, location, contacts, SMS, call log, photos.</li>
    <li>The microphone is on only while you record; the camera only while you scan the pairing code.</li>
    <li>Everything goes only to your paired PC over your own network. Before any storyteller sees it, the PC scrubs it like its own data.</li>
  </ul>

  <div class="card">
    <dl class="kv">
      <dt>Paired with</dt><dd>{st.pc_name} ({st.pc_address})</dd>
      <dt>Certificate</dt><dd><code>{st.pin?.slice(0, 16)}…</code></dd>
      <dt>Phone id</dt><dd><code>{st.device_id}</code></dd>
      <dt>App</dt><dd>{st.version}{st.debug ? " (debug)" : ""}</dd>
    </dl>
    <button type="button" class="btn danger block" onclick={doUnpair}>Unpair from this PC</button>
  </div>
</section>
