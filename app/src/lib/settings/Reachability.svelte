<script lang="ts">
  import { onDestroy, onMount } from "svelte";
  import { companionCheck, companionFixFirewall, companionOpenNetworkSettings, type ReachCheck, type Reachability } from "../companion";
  import { has, msg, t, tm, type Msg } from "../i18n.svelte";

  // `live`: re-check every 15 s (while a pairing code is on screen), so a phone's first
  // connection shows up here at once.
  let { live = false }: { live?: boolean } = $props();
  let r: Reachability | null = $state(null);
  let busy = $state(false);
  let note: Msg | string = $state("");
  let timer: ReturnType<typeof setInterval> | undefined;

  async function check() {
    busy = true;
    note = "";
    try {
      r = await companionCheck();
    } catch (e) {
      note = String(e);
    } finally {
      busy = false;
    }
  }

  async function repair() {
    busy = true;
    note = "";
    try {
      r = await companionFixFirewall();
      note = msg("ui.reach.repaired");
    } catch (e) {
      note = String(e);
    } finally {
      busy = false;
    }
  }

  const icon = { ok: "✓", warn: "!", fail: "✗" } as const;
  // the Rust side sends a message key and its values; older builds only English text
  const title = (c: ReachCheck) => (c.key && has(`ui.reach.${c.key}.title`) ? t(`ui.reach.${c.key}.title`, c.params) : c.title);
  const detail = (c: ReachCheck) => (c.key && has(`ui.reach.${c.key}.detail`) ? t(`ui.reach.${c.key}.detail`, c.params) : c.detail);

  onMount(() => {
    check();
    timer = setInterval(() => { if (live && !busy) check(); }, 15000);
  });
  onDestroy(() => clearInterval(timer));
</script>

<section class="reach" aria-label={t("ui.reach.title")}>
  <div class="row">
    <h3 class="sub">{t("ui.reach.title")}</h3>
    <button type="button" class="btn" disabled={busy} onclick={check}>{busy ? t("ui.common.checking") : t("ui.common.check_again")}</button>
  </div>
  {#if r}
    <ul class="checks">
      {#each r.checks as c (c.id)}
        <li class="check {c.status}" data-check={c.id}>
          <span class="mark" aria-hidden="true">{icon[c.status]}</span>
          <div>
            <b>{title(c)}</b>
            <p class="hint">{detail(c)}</p>
            {#if c.fix === "repair_firewall"}
              <button type="button" class="btn primary" disabled={busy} onclick={repair}>{t("ui.reach.repair")}</button>
              <span class="hint">{t("ui.reach.repair_hint")}</span>
            {:else if c.fix === "network_settings"}
              <button type="button" class="btn primary" onclick={() => companionOpenNetworkSettings()}>{t("ui.reach.network")}</button>
              <span class="hint">{t("ui.reach.network_hint_1")}<b>{t("ui.reach.network_private")}</b>{t("ui.reach.network_hint_2")}</span>
            {/if}
          </div>
        </li>
      {/each}
    </ul>
  {/if}
  {#if note}<p class="hint" role="status">{tm(note)}</p>{/if}
</section>

<style>
  .reach { margin-top: 12px; }
  .row { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; justify-content: space-between; }
  .checks { list-style: none; padding: 0; margin: 8px 0; display: grid; gap: 8px; }
  .check { display: flex; gap: 10px; align-items: flex-start; }
  .check p { margin: 2px 0 6px; }
  .mark { font-weight: 700; width: 1.4em; text-align: center; flex: none; }
  .ok .mark { color: var(--a-5); }
  .warn .mark { color: var(--a-2); }
  .fail .mark { color: var(--a-3); }
  .sub { font-size: 1rem; margin: 0; }
</style>
