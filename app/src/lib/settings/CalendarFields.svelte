<script lang="ts">
  // Settings → Capture → Calendar (docs/CALENDAR.md): off by default; turning it on asks
  // Google for read-only calendar access on the same sign-in as Sync & backup.
  import { onMount } from "svelte";
  import { calendarConnect, calendarDisconnect, calendarStatus, calendarSync, type CalendarStatus } from "../calendar";
  import { fmtDateTime, t, tmsg } from "../i18n.svelte";
  import type { SettingsValues } from "../settings-types";
  import Row from "./Row.svelte";

  let { values = $bindable(), onchange }: { values: SettingsValues; onchange: () => void } = $props();

  let st = $state<CalendarStatus | null>(null);
  let busy = $state("");
  let note = $state("");

  async function run(what: string, f: () => Promise<CalendarStatus>) {
    busy = what;
    note = "";
    try {
      st = await f();
    } catch (e) {
      note = tmsg(e);
    } finally {
      busy = "";
    }
  }

  // the list is empty until a sync ran with the setting saved
  const connect = () => run("connect", async () => {
    const s = await calendarConnect();
    return s.calendar_list.length ? s : calendarSync();
  });

  const chosen = (c: { id: string; primary: boolean }) => (values.calendar!.calendars.length ? values.calendar!.calendars.includes(c.id) : c.primary);

  function pick(id: string, on: boolean) {
    const now = (st?.calendar_list ?? []).filter(chosen).map((c) => c.id);
    values.calendar!.calendars = on ? [...now, id] : now.filter((x) => x !== id);
  }

  function disconnect() {
    if (!confirm(t("ui.calendar.disconnect_confirm"))) return;
    values.calendar!.on = false;
    onchange();
    run("disconnect", calendarDisconnect);
  }

  onMount(() => run("status", calendarStatus));
</script>

<h2>{t("ui.calendar.legend")}</h2>
<p class="gd">{t("ui.calendar.collected")}</p>
<Row label={t("ui.calendar.on")} hint={t("ui.calendar.on_hint")} for="cal-on">
  <span class="switch"><input id="cal-on" type="checkbox" bind:checked={values.calendar!.on}
    onchange={(e) => { if (e.currentTarget.checked && st && !st.connected) connect(); }} /><i></i></span>
</Row>
{#if values.calendar!.on && st}
  {#if st.connected}
    <div class="sblock">
      <p class="account" data-nosave>
        <span>{t("ui.calendar.connected_as", { email: st.email ?? "Google" })}</span>
        <button type="button" class="btn small" data-action="calendar-sync" disabled={!!busy} onclick={() => run("sync", calendarSync)}>{t("ui.calendar.sync_now")}</button>
        <button type="button" class="btn small" disabled={!!busy} onclick={disconnect}>{t("ui.calendar.disconnect")}</button>
      </p>
      <p class="hint">{t("ui.calendar.last_sync", { when: st.last_sync_ms ? fmtDateTime(new Date(st.last_sync_ms).toISOString()) : t("ui.common.never") })}</p>
      {#if st.error}<p class="notice err" role="alert">{tmsg(st.error)}</p>{/if}
      {#if st.calendar_list.length}
        <div class="cals" role="group" aria-label={t("ui.calendar.which")}>
          <p>{t("ui.calendar.which")}</p>
          {#each st.calendar_list as c (c.id)}
            <label><input type="checkbox" checked={chosen(c)} onchange={(e) => pick(c.id, e.currentTarget.checked)} /> <span>{c.name || c.id}</span></label>
          {/each}
        </div>
      {/if}
    </div>
    <Row label={t("ui.calendar.location")} hint={t("ui.calendar.location_hint")} for="cal-loc">
      <span class="switch"><input id="cal-loc" type="checkbox" bind:checked={values.calendar!.location} /><i></i></span>
    </Row>
  {:else}
    <div class="sblock" data-nosave>
      <button type="button" class="btn primary" data-action="calendar-connect" disabled={!!busy} onclick={connect}>
        {busy === "connect" ? t("ui.relay.connecting") : t("ui.calendar.connect")}
      </button>
      {#if busy === "connect"}<p class="hint">{t("ui.relay.connect_hint")}</p>{/if}
    </div>
  {/if}
  {#if note}<p class="notice err" role="alert">{note}</p>{/if}
{/if}

<style>
  .cals p { margin: 8px 0 4px; font-weight: 600; }
  .cals label { display: flex; gap: 8px; align-items: center; margin: 4px 0; padding: 0; border: 0; }
  .cals input { width: auto; margin: 0; }
  .account { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
</style>
