<script lang="ts">
  // 0.10.1: a searchable multi-select for a list of apps or websites (Settings › Privacy,
  // Capture, Storytellers; the wizard), instead of typing exe names and domains.
  // The list: apps the owner used (time this week), programs installed on this PC, phone
  // apps (badge); for sites the Chrome history's domains (visits). Chosen entries are chips;
  // a typed entry (a pattern like *.bank.example, an app not seen yet) is added as is after
  // the same checks the pipeline makes. Keyboard: type to search, ↑/↓ to move, Enter to
  // pick or unpick, Esc to clear the search (a second Esc closes the side panel).
  // The search box carries `id`, so labels, the problem list's jump and the red marks of
  // validation.ts work as they did with the text box. Everything stays on this PC.
  import { onMount, untrack } from "svelte";
  import Icon from "../Icon.svelte";
  import { appIcon, siteIcon } from "../icons.svelte";
  import { fmtMinutes, msg, t, tm, type Msg } from "../i18n.svelte";
  import { check, covers, isPattern, same, search, toggle, type PickItem, type PickKind } from "./pick";
  import { itemsFor, loadPicks, picks } from "./pick-sources.svelte";

  let { value = $bindable([]), id, kind, placeholder = "", phone = true, label = undefined, describedby = undefined }: {
    value: string[]; id: string; kind: PickKind; placeholder?: string; phone?: boolean; label?: string; describedby?: string;
  } = $props();

  const LIMIT = 60;
  let q = $state("");
  let active = $state(-1);
  let problem: Msg | "" = $state("");
  let root: HTMLElement | undefined = $state();
  let list: HTMLElement | undefined = $state();
  let input: HTMLInputElement | undefined = $state();
  // a native listener (not Svelte's delegated one): Esc must stop here, before the side
  // panel or anything else around the picker sees it
  $effect(() => {
    const el = input;
    el?.addEventListener("keydown", onkeydown);
    return () => el?.removeEventListener("keydown", onkeydown);
  });
  const listId = $derived(`${id}-list`);

  const items = $derived(itemsFor(picks.src, kind, phone));
  const byKey = $derived(new Map(items.map((it) => [it.key.toLowerCase(), it])));
  const found = $derived(search(items, q));
  const shown = $derived(found.slice(0, LIMIT));
  /** the typed text, if it is not already one of the results or a chosen entry */
  const custom = $derived.by(() => {
    const v = q.trim();
    if (!v) return null;
    const c = check(kind, v);
    const val = c.ok ? c.value : v;
    if (shown.some((it) => same(it.key, val)) || value.some((x) => same(x, val))) return null;
    // half-typed text that is not an entry yet ("git"): offered only when nothing matches,
    // so Enter can say what is missing
    if (!c.ok && shown.length) return null;
    return { text: val, ok: c.ok };
  });
  const count = $derived(shown.length + (custom ? 1 : 0));

  $effect(() => {
    // a new search starts at its first result
    void q;
    untrack(() => {
      active = q.trim() ? 0 : -1;
      problem = "";
    });
  });

  const chosen = (key: string) => value.some((x) => same(x, key));

  function changed(next: string[]) {
    value = next;
    // Settings saves on a form `change`: tell it (the search box itself is data-nosave)
    root?.dispatchEvent(new Event("change", { bubbles: true }));
  }

  function pick(it: PickItem) {
    changed(toggle(value, it.key));
  }

  function addCustom() {
    const c = check(kind, q);
    if (!c.ok) {
      problem = msg(`ui.picker.bad_${c.error}`);
      return;
    }
    if (!chosen(c.value)) changed([...value, c.value]);
    q = "";
  }

  function remove(v: string) {
    changed(value.filter((x) => x !== v));
    document.getElementById(id)?.focus();
  }

  function activate(i: number) {
    if (i < 0) return;
    if (i < shown.length) pick(shown[i]);
    else if (custom) addCustom();
  }

  function move(d: number) {
    if (!count) return;
    active = active < 0 ? (d > 0 ? 0 : count - 1) : (active + d + count) % count;
    list?.querySelector(`[data-i="${active}"]`)?.scrollIntoView?.({ block: "nearest" });
  }

  function onkeydown(e: KeyboardEvent) {
    if (e.key === "ArrowDown") { e.preventDefault(); move(1); }
    else if (e.key === "ArrowUp") { e.preventDefault(); move(-1); }
    else if (e.key === "Home" && active >= 0 && !q) { e.preventDefault(); active = 0; }
    else if (e.key === "Enter") {
      e.preventDefault(); // never submits the Settings form
      if (active >= 0) activate(active);
      else if (q.trim()) addCustom();
    } else if (e.key === "Escape" && (q || active >= 0)) {
      e.preventDefault();
      e.stopPropagation(); // the first Esc clears; the side panel closes on the next
      q = "";
      active = -1;
    }
  }

  function chip(v: string) {
    const it = byKey.get(v.toLowerCase());
    if (it) return { name: it.name, icon: it.icon, phone: it.phone, tag: "" };
    if (isPattern(v)) {
      const n = items.filter((x) => covers(v, x.key, kind)).length;
      return { name: v, icon: undefined, phone: false, tag: t("ui.picker.pattern", { count: n }) };
    }
    // a site entry also covers its subdomains (mail.example.com is seen -> example.com is)
    if (kind === "sites" && items.some((x) => covers(v, x.key, kind))) return { name: v, icon: undefined, phone: false, tag: "" };
    return { name: v, icon: undefined, phone: false, tag: picks.src ? t("ui.picker.not_seen") : "" };
  }

  function usage(it: PickItem): string {
    if (kind === "sites") {
      if (it.week_visits) return t("ui.picker.visits_week", { count: it.week_visits });
      return it.visits ? t("ui.picker.visits_days", { count: it.visits, days: picks.src?.days ?? 90 }) : "";
    }
    if (it.week_sec >= 60) return t("ui.picker.week", { time: fmtMinutes(it.week_sec / 60) });
    if (it.total_sec >= 60) return t("ui.picker.days", { time: fmtMinutes(it.total_sec / 60), days: picks.src?.days ?? 90 });
    if (it.recorded) return t("ui.picker.seen");
    return it.installed ? t("ui.picker.installed") : "";
  }

  // 0.14: the real icon found on this PC (the exe's, the phone's, Chrome's favicon), in the background
  const realIcon = (key: string) => (isPattern(key) ? null : kind === "apps" ? appIcon(key) : siteIcon(key));

  // a letter in a colored circle when there is no icon (yet, or none on this PC)
  const hue = (s: string) => ([...s].reduce((h, c) => (h * 31 + c.charCodeAt(0)) >>> 0, 7) % 8) + 1;
  const letter = (s: string) => (s.replace(/^[^\p{L}\p{N}]+/u, "")[0] ?? "?").toUpperCase();

  onMount(() => {
    loadPicks();
  });
</script>

<div class="picker" bind:this={root} data-picker={kind} data-testid="picker-{id}">
  {#if value.length}
    <ul class="chips" aria-label={t("ui.picker.chosen", { count: value.length })}>
      {#each value as v (v)}
        {@const c = chip(v)}
        {@const ic = c.icon ?? realIcon(v)}
        <li class="pchip" data-chip={v} title={v}>
          {#if ic}<img class="av" src={ic} alt="" data-icon />{:else}<span class="av letter" style="--h: var(--a-{hue(v.toLowerCase())})" aria-hidden="true">{letter(c.name)}</span>{/if}
          <span class="cn">{c.name}</span>
          {#if !same(c.name, v)}<span class="ck">{v}</span>{/if}
          {#if c.phone}<span class="badge grey ph"><Icon name="phone" size="xs" />{t("ui.picker.phone")}</span>{/if}
          {#if c.tag}<span class="badge {isPattern(v) ? 'grey' : 'warn'}" data-tag>{c.tag}</span>{/if}
          <button type="button" class="x" aria-label={t("ui.picker.remove", { name: c.name })} onclick={() => remove(v)}><Icon name="x" size="xs" /></button>
        </li>
      {/each}
    </ul>
  {:else}
    <p class="hint none">{t("ui.picker.none")}</p>
  {/if}

  <div class="pbox">
    <Icon name="search" size="sm" />
    <input {id} type="text" role="combobox" autocomplete="off" spellcheck="false" data-nosave
      aria-expanded="true" aria-controls={listId} aria-autocomplete="list" aria-label={label}
      aria-activedescendant={active >= 0 ? `${listId}-${active}` : undefined} aria-describedby={describedby}
      placeholder={placeholder || t(kind === "apps" ? "ui.picker.search_apps" : "ui.picker.search_sites")}
      bind:value={q} bind:this={input} onfocus={() => loadPicks()} />
  </div>

  <ul class="results" role="listbox" id={listId} bind:this={list} aria-multiselectable="true" aria-label={t(kind === "apps" ? "ui.picker.list_apps" : "ui.picker.list_sites")}>
    {#each shown as it, i (it.key)}
      {@const sel = chosen(it.key)}
      {@const u = usage(it)}
      {@const ic = it.icon ?? realIcon(it.key)}
      <!-- svelte-ignore a11y_click_events_have_key_events (the search box handles the keys: aria-activedescendant) -->
      <li role="option" id="{listId}-{i}" data-i={i} data-key={it.key} aria-selected={sel} class:active={i === active} class:sel
        onclick={() => { active = i; pick(it); }} onmousemove={() => (active = i)}>
        <span class="cb" aria-hidden="true">{#if sel}<Icon name="check" size="xs" />{/if}</span>
        {#if ic}<img class="av" src={ic} alt="" data-icon />{:else}<span class="av letter" style="--h: var(--a-{hue(it.key.toLowerCase())})" aria-hidden="true">{letter(it.name)}</span>{/if}
        <span class="nm"><b>{it.name}</b><small>{#if !same(it.name, it.key)}<span class="mono">{it.key}</span>{/if}{#if !same(it.name, it.key) && u}{" · "}{/if}{#if u}<span class="use">{u}</span>{/if}</small></span>
        {#if it.phone}<span class="badge grey ph"><Icon name="phone" size="xs" />{t("ui.picker.phone")}</span>{/if}
      </li>
    {/each}
    {#if custom}
      <!-- svelte-ignore a11y_click_events_have_key_events (Enter in the search box) -->
      <li role="option" id="{listId}-{shown.length}" data-i={shown.length} data-custom aria-selected="false" class="custom" class:active={active === shown.length}
        onclick={() => addCustom()} onmousemove={() => (active = shown.length)}>
        <span class="cb plus" aria-hidden="true">+</span>
        <span class="nm"><b>{t("ui.picker.add_custom", { value: custom.text })}</b><small>{t(kind === "apps" ? "ui.picker.custom_apps" : "ui.picker.custom_sites")}</small></span>
      </li>
    {/if}
    {#if !shown.length && !custom}
      <li class="empty" role="presentation">{picks.loading ? t("ui.picker.loading") : q.trim() ? t("ui.picker.no_match") : t(kind === "apps" ? "ui.picker.empty_apps" : "ui.picker.empty_sites")}</li>
    {/if}
  </ul>
  {#if found.length > LIMIT}<p class="hint more">{t("ui.picker.more", { count: found.length - LIMIT })}</p>{/if}
  {#if problem}<p class="field-error" role="alert" data-testid="picker-problem">{tm(problem)}</p>{/if}
  {#if picks.src?.busy}<p class="hint">{t("ui.picker.busy")}</p>{/if}
  <p class="hint">{t(kind === "apps" ? "ui.picker.hint_apps" : "ui.picker.hint_sites")}</p>
</div>

<style>
  .picker { display: grid; gap: 8px; min-width: 0; }
  .chips { list-style: none; margin: 0; padding: 0; display: flex; flex-wrap: wrap; gap: 6px; }
  .pchip { display: inline-flex; align-items: center; gap: 6px; max-width: 100%; min-width: 0; padding: 3px 4px 3px 4px; border-radius: 999px;
    background: var(--bg-3); font-size: 13px; }
  .pchip .cn { font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; min-width: 0; }
  .pchip .ck { color: var(--ink-2); font-family: var(--mono); font-size: 11.5px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; min-width: 0; }
  .pchip .x { display: inline-grid; place-items: center; width: 22px; height: 22px; flex: none; border: 0; border-radius: 999px; background: none; color: var(--ink-2); cursor: pointer; padding: 0; }
  .pchip .x:hover, .pchip .x:focus-visible { background: var(--rule-2); color: var(--ink); }
  .av { width: 20px; height: 20px; flex: none; border-radius: 5px; object-fit: contain; }
  .av.letter { display: inline-grid; place-items: center; border-radius: 999px; font: 700 11px var(--sans); color: #fff; background: var(--h, var(--a-4)); }
  .pbox { display: flex; align-items: center; gap: 8px; border: 1px solid var(--rule-2); border-radius: 10px; padding: 0 10px; color: var(--ink-3); background: var(--bg-2); }
  .pbox:focus-within { border-color: var(--rail); }
  .pbox input { border: 0 !important; background: none !important; box-shadow: none !important; outline: none; padding: 9px 0 !important; flex: 1; min-width: 0; }
  .results { list-style: none; margin: 0; padding: 4px; border: 1px solid var(--rule); border-radius: 10px; max-height: min(340px, 48vh); overflow: auto; overscroll-behavior: contain; }
  .results li { display: flex; align-items: center; gap: 10px; padding: 7px 8px; border-radius: 8px; cursor: pointer; min-width: 0; }
  .results li.active { background: var(--accent-soft); }
  .results li.empty { cursor: default; color: var(--ink-2); font-size: 13px; }
  .cb { display: inline-grid; place-items: center; width: 18px; height: 18px; flex: none; border: 1.5px solid var(--rule-2); border-radius: 5px; color: var(--accent-ink); }
  li.sel .cb { background: var(--rail); border-color: var(--rail); }
  .cb.plus { border-style: dashed; color: var(--ink-2); font-weight: 700; line-height: 1; }
  .nm { display: grid; min-width: 0; flex: 1; }
  .nm b { font-weight: 500; font-size: 14px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .nm small { color: var(--ink-2); font-size: 12px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .nm small .mono { font-family: var(--mono); font-size: 11.5px; color: var(--ink-3); }
  .use { font-variant-numeric: tabular-nums; }
  .ph { display: inline-flex; align-items: center; gap: 3px; flex: none; }
  .badge { flex: none; }
  .none { font-style: italic; }
</style>
