<script lang="ts">
  // 0.9 Settings (docs/mockups/app-redesign.html, approved): 8 tabs, rows of title +
  // description + control, side-panel sub-pages for lists and editors, a search that
  // finds any setting, and autosave: every change is checked and saved by itself
  // ("Saved."). A value the pipeline rejects is not saved; the problem list names each
  // field with its tab and jumps there (validation.ts, shared with the wizard).
  import { onMount, tick, untrack } from "svelte";
  import Icon from "./Icon.svelte";
  import { configReset, configSave, configShow, openDataFolder, soulList } from "./api";
  import { LANGS, msg, normalize, resolve, t, tm, type Msg } from "./i18n.svelte";
  import { MUSIC_DEFAULTS, type ConfigShow, type SettingsValues } from "./settings-types";
  import MusicFields from "./settings/MusicFields.svelte";
  import QuickNoteRows from "./settings/QuickNoteRows.svelte";
  import FieldError from "./settings/FieldError.svelte";
  import ListArea from "./settings/ListArea.svelte";
  import ModesFields from "./settings/ModesFields.svelte";
  import BossFields from "./settings/BossFields.svelte";
  import CalendarFields from "./settings/CalendarFields.svelte";
  import MyStyle from "./settings/MyStyle.svelte";
  import PhoneCompanion from "./settings/PhoneCompanion.svelte";
  import SyncBackup from "./settings/SyncBackup.svelte";
  import { activeTable } from "./settings/llm";
  import Picker from "./settings/Picker.svelte";
  import Required from "./settings/Required.svelte";
  import Row from "./settings/Row.svelte";
  import ResumeToggle from "./ResumeToggle.svelte";
  import Storage from "./settings/Storage.svelte";
  import Souls from "./settings/Souls.svelte";
  import StorytellerFields from "./settings/StorytellerFields.svelte";
  import SubPage from "./settings/SubPage.svelte";
  import Updates from "./settings/Updates.svelte";
  import { markInvalid, reveal, summarize, type Problem } from "./settings/validation";
  import { applyTheme, theme, type Theme } from "./theme.svelte";
  import { BUILTIN_VOICES, type Soul } from "./types";

  let { onsaved, tab: initialTab = "", onhealth, ontab }: { onsaved?: () => void; tab?: string; onhealth?: () => void; ontab?: (tab: string) => void } = $props();

  const TABS = ["profile", "storytellers", "privacy", "capture", "music", "phone", "ai", "storage", "app", "advanced"] as const;
  type Tab = (typeof TABS)[number];
  const HELP: Record<Tab, [string, string][]> = {
    profile: [["profile", "docs/NARRATOR.md"], ["episodes", "docs/TESTING-M2.md"]],
    storytellers: [["souls", "docs/SOULS.md"], ["modes", "docs/MODES.md"], ["narrator", "docs/NARRATOR.md"], ["languages", "docs/TESTING-0.7.md"]],
    privacy: [["privacy", "docs/PRD.md"], ["scrubber", "docs/TESTING-M1.md"], ["data", "docs/DATA_MODEL.md"]],
    capture: [["voice", "docs/TESTING-M4.md"], ["photos", "docs/TESTING-M5.md"], ["day", "docs/DATA_MODEL.md"]],
    music: [["music", "docs/PRD.md"], ["privacy", "docs/PRD.md"], ["phone", "docs/ANDROID_COMPANION.md"]],
    phone: [["phone", "docs/ANDROID_COMPANION.md"], ["android", "docs/TESTING-ANDROID.md"]],
    ai: [["narrator", "docs/NARRATOR.md"], ["episodes", "docs/TESTING-M2.md"], ["privacy", "docs/PRD.md"]],
    storage: [["data", "docs/DATA_MODEL.md"], ["voice", "docs/TESTING-M4.md"], ["photos", "docs/TESTING-M5.md"]],
    app: [["tray", "docs/TESTING-M3.md"], ["updates", "docs/RELEASING.md"], ["i18n", "docs/I18N.md"]],
    advanced: [["selftest", "docs/SELFTEST.md"], ["data", "docs/DATA_MODEL.md"], ["lookback", "docs/TESTING-M6.md"]],
  };

  let info = $state<ConfigShow | null>(null);
  let values = $state<SettingsValues | null>(null);
  let errors: Record<string, string> = $state({});
  let status: Msg | string = $state("");
  let loadError = $state("");
  let saving = $state(false);
  let queued = false;
  let queuedExplicit = false;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let problems: Problem[] = $state([]);
  let tab: Tab = $state(untrack(() => ((TABS as readonly string[]).includes(initialTab) ? (initialTab as Tab) : "profile")));
  let query = $state("");
  let body: HTMLElement | undefined = $state();
  let souls: Soul[] = $state([]);
  let confirmReset = $state(false);

  // the open tab is the page an update restart comes back to
  $effect(() => ontab?.(tab));

  // red fields: aria-invalid + aria-describedby on every input with an error (after render)
  $effect(() => {
    const e = errors;
    tick().then(() => markInvalid(e));
  });

  async function load() {
    try {
      info = await configShow();
      const v = $state.snapshot(info.values) as SettingsValues;
      v.app ??= { autostart: true, morning_time: "08:30" };
      v.app.nudge ??= true;
      v.app.nudge_time ??= "21:00";
      v.quicknote = { enabled: v.quicknote?.enabled !== false, hotkey: v.quicknote?.hotkey || "Ctrl+Alt+N" };
      v.voice ??= { enabled: true, whisper_model: "small", keep_audio_days: 30, max_minutes: 10 };
      v.language ??= { app: "auto", stories: "same" };
      v.notify ??= { toast: true };
      v.notify.toast ??= true;
      v.passive_apps ??= [];
      v.passive_title_patterns ??= [];
      v.retention_bronze_days ??= 30;
      v.music = { ...MUSIC_DEFAULTS, ...(v.music ?? {}) };
      v.health = { phone: false, ...(v.health ?? {}) };
      v.calendar = { on: false, calendars: [], location: false, ...(v.calendar ?? {}) };
      v.screenshots ??= { enabled: false, max_per_day: 200, polaroid_filter: true, exclude_apps: [], exclude_title_patterns: [], ocr_to_storyteller: "local_only", keep_unchosen_days: 0, keep_chosen_days: 0 };
      v.screenshots.keep_unchosen_days ??= 0;
      v.screenshots.keep_chosen_days ??= 0;
      values = v;
      loadError = "";
    } catch (e) {
      loadError = String(e);
    }
    souls = (await soulList().catch(() => null))?.souls?.filter((s) => !s.builtin && !s.errors?.name) ?? souls;
  }

  /** Autosave: any change, a moment later (typing in a field saves when you leave it). */
  function schedule() {
    clearTimeout(timer);
    timer = setTimeout(save, 350);
  }

  /** `explicit`: Save now (or Enter): also jumps to the first problem. Autosave never
   *  moves you away from what you are doing. */
  async function save(explicit = false) {
    clearTimeout(timer);
    if (!values) return;
    if (saving) {
      queued = true;
      queuedExplicit ||= explicit;
      return;
    }
    saving = true;
    status = msg("ui.common.saving");
    try {
      const r = await configSave($state.snapshot(values) as SettingsValues);
      errors = r.errors ?? {};
      problems = r.ok ? [] : summarize(errors, values);
      if (r.ok) {
        status = msg("ui.settings.saved");
        info = await configShow().catch(() => info);
        onsaved?.();
      } else {
        status = msg("ui.settings.fix_fields", { count: problems.length, list: problems.map((p) => p.label).join(", ") });
        if (explicit && problems[0]) await jump(problems[0]);
      }
    } catch (e) {
      status = msg("ui.settings.save_failed", { error: String(e) });
    } finally {
      saving = false;
      if (queued) {
        const jumpNext = queuedExplicit;
        queued = false;
        queuedExplicit = false;
        save(jumpNext);
      }
    }
  }

  /** The tab that holds an input (every tab stays in the page, hidden). */
  function tabOf(input: string | null): Tab | null {
    const el = input ? document.getElementById(input) : null;
    return ((el?.closest("[data-tab]") as HTMLElement | null)?.dataset.tab as Tab) ?? null;
  }

  async function jump(p: Problem) {
    const to = tabOf(p.input);
    if (to) {
      query = "";
      tab = to;
      await tick();
    }
    reveal(p.input);
  }

  async function reset() {
    if (!confirmReset) {
      confirmReset = true;
      return;
    }
    confirmReset = false;
    const r = await configReset();
    status = r.backup ? msg("ui.settings.reset_backup", { path: r.backup }) : msg("ui.settings.reset_done");
    await load();
  }

  /** A row's text for the settings search, without a picker's choices (searching
   *  "zoom" should not find every list Zoom could be added to). */
  function searchText(el: HTMLElement): string {
    let s = "";
    const w = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    for (let n = w.nextNode(); n; n = w.nextNode()) {
      if (!n.parentElement?.closest(".picker .results")) s += n.textContent ?? "";
    }
    return s.toLowerCase();
  }

  // search: every tab is shown, rows that do not match are hidden
  $effect(() => {
    const q = query.trim().toLowerCase();
    const root = body;
    if (!root) return;
    tick().then(() => {
      for (const g of root.querySelectorAll<HTMLElement>(".sgroup")) {
        let any = false;
        const title = (g.querySelector(":scope > h2")?.textContent ?? "").toLowerCase();
        for (const item of g.querySelectorAll<HTMLElement>(":scope > .srow, :scope > details.subpage, :scope > .sblock")) {
          const hit = !q || title.includes(q) || searchText(item).includes(q);
          item.hidden = !hit;
          any ||= hit;
        }
        g.hidden = !any;
      }
    });
  });

  const tabCount = (x: Tab) => problems.filter((p) => tabOf(p.input) === x).length;
  const count = (n: number | undefined) => t("ui.settings.items", { count: n ?? 0 });
  const system = $derived(normalize(info?.system_language) ?? resolve("auto"));
  const systemName = $derived(LANGS.find((l) => l.code === system)?.name ?? system);
  const provider = $derived.by(() => {
    if (!values) return "";
    const m = activeTable(values.llm).model;
    return t(`ui.storyteller.provider.${values.llm.provider}`) + (m && values.llm.provider !== "none" ? ` · ${m}` : "");
  });
  const crumb = (x: Tab) => `${t("ui.app.settings")} › ${t(`ui.settings.tab.${x}`)}`;

  onMount(() => {
    load();
    return () => clearTimeout(timer);
  });
</script>

<div class="setwrap" data-testid="settings">
  <section class="settings" aria-label={t("ui.app.settings")}>
    <h1 class="page-title">{t("ui.app.settings")}</h1>
    <p class="lede"><Icon name="check" size="xs" /> {t("ui.settings.autosave")}</p>
    {#if loadError}<p class="notice err" role="alert">{loadError}</p>{/if}
    {#if info && !info.ok}
      <div class="notice err" role="alert">
        <p><b>{t("ui.settings.broken")}</b></p>
        <pre class="errtext">{info.error}</pre>
        <p>{t("ui.settings.broken_hint")}</p>
        <button type="button" class="btn primary" onclick={() => { confirmReset = true; reset(); }}>{t("ui.settings.reset")}</button>
      </div>
    {/if}
    {#if info && info.warnings.length}
      <div class="notice">{#each info.warnings as w (w)}<p>{w}</p>{/each}</div>
    {/if}

    <label class="setsearch"><Icon name="search" size="sm" /><span class="sr-only">{t("ui.settings.find")}</span>
      <input type="search" id="set-search" bind:value={query} placeholder={t("ui.settings.find_ph")} data-testid="settings-search" /></label>

    <div class="tabs settabs" role="tablist" aria-label={t("ui.settings.tabs")} hidden={!!query.trim()}>
      {#each TABS as x (x)}
        <button type="button" role="tab" aria-selected={tab === x} data-stab={x} onclick={() => (tab = x)}>{t(`ui.settings.tab.${x}`)}{#if tabCount(x)}<span class="badge bad">{tabCount(x)}</span>{/if}</button>
      {/each}
    </div>

    {#if problems.length}
      <div class="notice err save-errors" role="alert" data-testid="save-errors">
        <b>{t("ui.settings.fix_fields", { count: problems.length, list: problems.map((p) => p.label).join(", ") })}</b>
        <ul>
          {#each problems as p (p.field)}
            {@const where = tabOf(p.input)}
            <li data-field={p.field} data-tab={undefined}>
              {#if where}<span class="where">{`${t(`ui.settings.tab.${where}`)} › `}</span>{/if}{#if p.input}<button type="button" onclick={() => jump(p)}>{p.label}</button>{:else}<b>{p.label}</b>{/if}: {p.message}
            </li>
          {/each}
        </ul>
      </div>
    {/if}

    {#if values && info}
      <p class="hint" data-testid="required-note">{t("ui.settings.required_note")}</p>
      <form bind:this={body} onsubmit={(e) => { e.preventDefault(); save(true); }} onchange={(e) => { if (!(e.target as HTMLElement).closest("[data-nosave]")) schedule(); }} novalidate>
        <!-- Profile -->
        <div data-tab="profile" hidden={!query.trim() && tab !== "profile"}>
          <div class="sgroup">
            <h2>{t("ui.settings.profile.legend")}</h2>
            <p class="gd">{t("ui.settings.profile.hint")}</p>
            <Row label={t("ui.settings.profile.name")} for="p-name" field="profile.name" {values} {errors}><input id="p-name" class="short" bind:value={values.profile.name} /></Row>
            <Row label={t("ui.settings.profile.role")} for="p-role" field="profile.role" {values} {errors}><input id="p-role" class="short" bind:value={values.profile.role} placeholder={t("ui.common.eg", { x: t("ui.settings.profile.role_ph") })} /></Row>
            <Row label={t("ui.settings.profile.city")} for="p-city" field="profile.city" {values} {errors}><input id="p-city" class="short" bind:value={values.profile.city} placeholder="Jakarta" /></Row>
            <Row label={t("ui.settings.profile.goal")} hint={t("ui.settings.row.goal_hint")} for="p-goal" field="profile.weekly_goal" {values} {errors} wide><input id="p-goal" bind:value={values.profile.weekly_goal} placeholder={t("ui.common.eg", { x: t("ui.settings.profile.goal_ph") })} /></Row>
            <SubPage id="jokes" crumb={crumb("profile")} label={t("ui.settings.row.jokes")} hint={t("ui.settings.row.jokes_hint")} value={count(values.profile.inside_jokes.length)} onclose={schedule}>
              <label for="p-jokes">{t("ui.settings.profile.jokes")}</label>
              <ListArea id="p-jokes" bind:value={values.profile.inside_jokes} placeholder={t("ui.common.eg", { x: t("ui.settings.profile.jokes_ph") })} rows={6} />
            </SubPage>
            <SubPage id="avoid" crumb={crumb("profile")} label={t("ui.settings.row.avoid")} hint={t("ui.settings.row.avoid_hint")} value={count(values.profile.avoid_topics.length)} onclose={schedule}>
              <label for="p-avoid">{t("ui.settings.profile.avoid")}</label>
              <ListArea id="p-avoid" bind:value={values.profile.avoid_topics} placeholder={t("ui.common.eg", { x: t("ui.settings.profile.avoid_ph") })} rows={6} />
            </SubPage>
          </div>
        </div>

        <!-- Storytellers -->
        <div data-tab="storytellers" hidden={!query.trim() && tab !== "storytellers"}>
          <div class="sgroup">
            <h2>{t("ui.settings.row.who_tells")}</h2>
            <Row label={t("ui.settings.day.voice")} hint={t("ui.settings.row.voice_hint")} for="d-voice" field="narrator.default_voice" {values} {errors}>
              <select id="d-voice" bind:value={values.narrator.default_voice}>
                {#each BUILTIN_VOICES as v (v)}<option value={v}>{t(`ui.settings.day.voice_${v}`)}</option>{/each}
                {#each souls as s (s.slug)}<option value={s.slug}>{s.name}</option>{/each}
              </select>
            </Row>
            <Row label={t("ui.settings.day.register")} hint={t("ui.settings.day.register_hint")} for="d-register" field="narrator.id_register" {values} {errors}>
              <select id="d-register" value={values.narrator.id_register ?? "auto"} onchange={(e) => (values!.narrator.id_register = e.currentTarget.value as "auto" | "aku-kamu" | "gue-lo")}>
                <option value="auto">{t("ui.settings.day.register_auto")}</option>
                <option value="aku-kamu">{t("ui.settings.day.register_aku")}</option>
                <option value="gue-lo">{t("ui.settings.day.register_gue")}</option>
              </select>
            </Row>
            <Row label={t("ui.language.stories")} hint={t("ui.language.stories_hint")} for="l-stories" field="language.stories" {values} {errors}>
              <select id="l-stories" bind:value={values.language!.stories}>
                <option value="same">{t("ui.language.same")}</option>
                {#each LANGS as l (l.code)}<option value={l.code}>{l.name}</option>{/each}
              </select>
            </Row>
          </div>
          <div class="sgroup">
            <h2>{t("ui.modes.settings.legend")}</h2>
            <div class="sblock"><ModesFields bind:values {errors} /></div>
          </div>
          <div class="sgroup"><h2>{t("ui.boss.title")}</h2><BossFields bind:values /></div>
          <div class="sgroup">
            <h2>{t("ui.style.title")}</h2>
            <SubPage id="my-style" crumb={crumb("storytellers")} label={t("ui.style.title")} hint={t("ui.style.hint")}>
              <div data-nosave><MyStyle {souls} /></div>
            </SubPage>
          </div>
          <div class="sgroup">
            <h2>{t("ui.souls.legend")}</h2>
            <div class="sblock" data-nosave><Souls defaultVoice={values.narrator.default_voice ?? "roast"} onchanged={() => { load(); onsaved?.(); }} /></div>
          </div>
        </div>

        <!-- Privacy -->
        <div data-tab="privacy" hidden={!query.trim() && tab !== "privacy"}>
          <div class="sgroup">
            <h2>{t("ui.settings.row.never_recorded")}</h2>
            <p class="gd">{t("ui.settings.privacy.hint")}</p>
            <SubPage id="pv-apps" crumb={crumb("privacy")} label={t("ui.settings.privacy.apps")} hint={t("ui.settings.row.apps_hint")} value={count(values.denylist_apps.length)} bad={!!errors.denylist_apps} onclose={schedule}>
              <Picker id="pv-apps" kind="apps" bind:value={values.denylist_apps} label={t("ui.settings.privacy.apps")} /><FieldError {errors} name="denylist_apps" />
            </SubPage>
            <SubPage id="pv-titles" crumb={crumb("privacy")} label={t("ui.settings.privacy.titles")} hint={t("ui.settings.row.titles_hint")} value={count(values.denylist_title_patterns.length)} onclose={schedule}>
              <ListArea id="pv-titles" bind:value={values.denylist_title_patterns} placeholder={t("ui.settings.row.titles_ph")} rows={6} />
            </SubPage>
            <SubPage id="pv-doms" crumb={crumb("privacy")} label={t("ui.settings.privacy.domains")} hint={t("ui.settings.row.domains_hint")} value={count(values.denylist_domains.length)} bad={!!errors.denylist_domains} onclose={schedule}>
              <Picker id="pv-doms" kind="sites" bind:value={values.denylist_domains} label={t("ui.settings.privacy.domains")} /><FieldError {errors} name="denylist_domains" />
            </SubPage>
          </div>
          <div class="sgroup">
            <h2>{t("ui.settings.row.understood")}</h2>
            <SubPage id="pv-work" crumb={crumb("privacy")} label={t("ui.settings.privacy.work")} hint={t("ui.settings.privacy.work_hint")} value={count(values.work_allowlist_domains.length)} bad={!!errors.work_allowlist_domains} onclose={schedule}>
              <Picker id="pv-work" kind="sites" bind:value={values.work_allowlist_domains} label={t("ui.settings.privacy.work")} /><FieldError {errors} name="work_allowlist_domains" />
            </SubPage>
            <SubPage id="pv-int" crumb={crumb("privacy")} label={t("ui.settings.privacy.internal")} hint={t("ui.settings.row.internal_hint")} value={count(values.internal_hostnames.length)} bad={!!errors.internal_hostnames} onclose={schedule}>
              <ListArea id="pv-int" bind:value={values.internal_hostnames} placeholder="corp.example.local" rows={6} /><FieldError {errors} name="internal_hostnames" />
            </SubPage>
          </div>
          {#if values.moments}
            <div class="sgroup" data-testid="moments-settings">
              <h2>{t("ui.moments.setting")}</h2>
              <p class="gd">{t("ui.moments.setting_hint")}</p>
              <Row label={t("ui.moments.enabled")} for="moments-on">
                <span class="switch"><input id="moments-on" type="checkbox" bind:checked={values.moments.enabled} data-testid="moments-enabled" /><i></i></span>
              </Row>
              <SubPage id="moments-never" crumb={crumb("privacy")} label={t("ui.moments.never_apps")} hint={t("ui.moments.never_apps_hint")} value={count(values.moments.never_apps.length)} onclose={schedule}>
                <Picker id="moments-never" kind="apps" bind:value={values.moments.never_apps} label={t("ui.moments.never_apps")} />
              </SubPage>
            </div>
          {/if}
          <div class="sgroup">
            <h2>{t("ui.settings.row.leaves")}</h2>
            <Row label={t("ui.settings.row.cloud")} hint={values.llm.allow_cloud ? t("ui.settings.row.cloud_on") : t("ui.settings.row.cloud_off")}>
              <button type="button" class="btn small" onclick={() => (tab = "ai")}>{t("ui.settings.tab.ai")}<Icon name="chev" size="xs" /></button>
            </Row>
          </div>
        </div>

        <!-- Capture -->
        <div data-tab="capture" hidden={!query.trim() && tab !== "capture"}>
          <div class="sgroup">
            <h2>{t("ui.settings.row.your_day")}</h2>
            <Row label={t("ui.settings.day.start")} hint={t("ui.settings.day.start_hint")} for="d-start" field="day_start" {values} {errors}><input id="d-start" class="short" type="time" bind:value={values.day_start} /></Row>
            <Row label={t("ui.settings.day.tz")} hint={t("ui.settings.day.tz_hint")} for="d-tz" field="timezone" {values} {errors}>
              <input id="d-tz" class="short" list="tz-list" bind:value={values.timezone} />
              <datalist id="tz-list"><option value="system"></option><option value="+07:00"></option><option value="+08:00"></option><option value="+09:00"></option><option value="UTC"></option></datalist>
            </Row>
          </div>
          <div class="sgroup">
            <h2>{t("ui.settings.shots.legend")}</h2>
            <p class="gd">{t("ui.settings.row.shots_hint")}</p>
            <Row label={t("ui.settings.shots.enable")} hint={t("ui.settings.row.shots_enable_hint")} for="s-on">
              <span class="switch"><input id="s-on" type="checkbox" bind:checked={values.screenshots!.enabled} /><i></i></span>
            </Row>
            <Row label={t("ui.settings.shots.polaroid")} for="s-pol"><span class="switch"><input id="s-pol" type="checkbox" bind:checked={values.screenshots!.polaroid_filter} /><i></i></span></Row>
            <SubPage id="shots-never" crumb={crumb("capture")} label={t("ui.settings.row.never_shot")} hint={t("ui.settings.row.never_shot_hint")}
              value={t("ui.settings.row.apps_titles", { apps: values.screenshots!.exclude_apps.length, titles: values.screenshots!.exclude_title_patterns.length })} onclose={schedule}>
              <label for="s-apps">{t("ui.settings.shots.apps")}</label>
              <Picker id="s-apps" kind="apps" phone={false} bind:value={values.screenshots!.exclude_apps} />
              <label for="s-titles">{t("ui.settings.shots.titles")}</label>
              <ListArea id="s-titles" bind:value={values.screenshots!.exclude_title_patterns} placeholder={t("ui.common.eg", { x: t("ui.settings.profile.avoid_ph") })} rows={5} />
            </SubPage>
            <Row label={t("ui.settings.shots.ocr")} for="s-ocr" field="screenshots.ocr_to_storyteller" {values} {errors} wide>
              <select id="s-ocr" bind:value={values.screenshots!.ocr_to_storyteller}>
                <option value="local_only">{t("ui.settings.shots.ocr_local")}</option>
                <option value="allowed">{t("ui.settings.shots.ocr_cloud")}</option>
                <option value="never">{t("ui.settings.shots.ocr_never")}</option>
              </select>
            </Row>
            <Row label={t("ui.settings.shots.max")} hint={t("ui.settings.row.max_hint")} for="s-max" field="screenshots.max_per_day" {values} {errors}>
              <input id="s-max" class="short" type="number" min="1" max="500" bind:value={values.screenshots!.max_per_day} />
            </Row>
          </div>
          <div class="sgroup" data-testid="calendar-settings">
            <CalendarFields bind:values onchange={schedule} />
          </div>
          <div class="sgroup">
            <h2>{t("ui.settings.voice.legend")}</h2>
            <Row label={t("ui.settings.voice.model")} hint={t("ui.settings.voice.hint")} for="v-model" field="voice.whisper_model" {values} {errors} wide>
              <select id="v-model" bind:value={values.voice!.whisper_model}>
                <option value="small">{t("ui.settings.voice.small")}</option>
                <option value="base">{t("ui.settings.voice.base")}</option>
                <option value="tiny">{t("ui.settings.voice.tiny")}</option>
              </select>
            </Row>
          </div>
          <div class="sgroup">
            <h2>{t("ui.settings.row.meetings")}</h2>
            <SubPage id="passive" crumb={crumb("capture")} label={t("ui.settings.row.passive")} hint={t("ui.settings.row.passive_hint")}
              value={count((values.passive_apps?.length ?? 0) + (values.passive_title_patterns?.length ?? 0))} onclose={schedule}>
              <label for="m-apps">{t("ui.settings.row.passive_apps")}</label>
              <Picker id="m-apps" kind="apps" bind:value={values.passive_apps} />
              <label for="m-titles">{t("ui.settings.row.passive_titles")}</label>
              <ListArea id="m-titles" bind:value={values.passive_title_patterns} placeholder="YouTube" rows={4} />
            </SubPage>
          </div>
        </div>

        <!-- Music (0.15) -->
        <div data-tab="music" hidden={!query.trim() && tab !== "music"}>
          <MusicFields bind:values {errors} crumb={crumb("music")} onclose={schedule} />
        </div>

        <!-- Phone -->
        <div data-tab="phone" hidden={!query.trim() && tab !== "phone"}>
          <div class="sgroup">
            <h2>{t("ui.settings.tab.phone")}</h2>
            <div class="sblock" data-nosave><PhoneCompanion /></div>
          </div>
          <div class="sgroup" data-testid="health-settings">
            <h2>{t("ui.health_data.legend")}</h2>
            <p class="gd">{t("ui.health_data.collected")}</p>
            <Row label={t("ui.health_data.phone")} hint={t("ui.health_data.phone_hint")} for="he-phone">
              <span class="switch"><input id="he-phone" type="checkbox" bind:checked={values.health!.phone} /><i></i></span>
            </Row>
          </div>
          <div class="sgroup">
            <h2>{t("ui.relay.title")}</h2>
            <div class="sblock" data-nosave><SyncBackup /></div>
          </div>
        </div>

        <!-- AI -->
        <div data-tab="ai" hidden={!query.trim() && tab !== "ai"}>
          <div class="sgroup">
            <h2>{t("ui.settings.row.writes")}</h2>
            <p class="gd">{t("ui.settings.row.writes_hint")} <b>{provider}</b></p>
            <div class="sblock"><StorytellerFields bind:llm={values.llm} {info} {errors} /></div>
          </div>
        </div>

        <!-- Storage -->
        <div data-tab="storage" hidden={!query.trim() && tab !== "storage"}>
          <Storage bind:values {errors} />
        </div>

        <!-- App -->
        <div data-tab="app" hidden={!query.trim() && tab !== "app"}>
          <div class="sgroup" data-testid="language">
            <h2>{t("ui.settings.row.look")}</h2>
            <Row label={t("ui.language.app")} hint={t("ui.language.app_hint")} for="l-app" field="language.app" {values} {errors}>
              <select id="l-app" bind:value={values.language!.app}>
                <option value="auto">{t("ui.language.auto", { name: systemName })}</option>
                {#each LANGS as l (l.code)}<option value={l.code}>{l.name}</option>{/each}
              </select>
            </Row>
            <Row label={t("ui.settings.row.theme")} hint={t("ui.settings.row.theme_hint")} for="a-theme">
              <select id="a-theme" value={theme.value} onchange={(e) => applyTheme(e.currentTarget.value as Theme)} data-nosave>
                <option value="system">{t("ui.app.theme_system")}</option>
                <option value="light">{t("ui.app.theme_light")}</option>
                <option value="dark">{t("ui.app.theme_dark")}</option>
              </select>
            </Row>
            <ResumeToggle />
          </div>
          <div class="sgroup">
            <h2>{t("ui.settings.row.mornings")}</h2>
            <Row label={t("ui.settings.app.autostart")} hint={t("ui.settings.app.autostart_hint")} for="a-autostart">
              <span class="switch"><input id="a-autostart" type="checkbox" bind:checked={values.app!.autostart} /><i></i></span>
            </Row>
            <Row label={t("ui.settings.app.morning")} hint={t("ui.settings.app.morning_hint")} for="a-morning" field="app.morning_time" {values} {errors}>
              <input id="a-morning" class="short" type="time" bind:value={values.app!.morning_time} />
            </Row>
            <Row label={t("ui.settings.app.nudge")} hint={t("ui.settings.app.nudge_hint")} for="a-nudge">
              <span class="switch"><input id="a-nudge" type="checkbox" bind:checked={values.app!.nudge} /><i></i></span>
            </Row>
            {#if values.app!.nudge}
              <Row label={t("ui.settings.app.nudge_at")} for="a-nudge-time" field="app.nudge_time" {values} {errors}>
                <input id="a-nudge-time" class="short" type="time" bind:value={values.app!.nudge_time} />
              </Row>
            {/if}
            <Row label={t("ui.settings.row.toast")} hint={t("ui.settings.row.toast_hint")} for="a-toast">
              <span class="switch"><input id="a-toast" type="checkbox" bind:checked={values.notify!.toast} /><i></i></span>
            </Row>
          </div>
          <QuickNoteRows bind:values {errors} />
          <Updates />
        </div>

        <!-- Advanced -->
        <div data-tab="advanced" hidden={!query.trim() && tab !== "advanced"}>
          <div class="sgroup">
            <h2>{t("ui.settings.folders")}</h2>
            <Row label={t("ui.settings.data")} for="f-data" wide>
              <div class="row"><input id="f-data" value={info.data_home} readonly /><button type="button" class="btn small" data-action="open-data" onclick={() => openDataFolder()}>{t("ui.settings.open_data")}</button></div>
            </Row>
            <Row label={t("ui.settings.stories_dir")} hint={t("ui.settings.stories_dir_hint", { path: info.stories_dir_effective })} for="f-stories" field="stories_dir" {values} {errors} wide>
              <input id="f-stories" bind:value={values.stories_dir} placeholder={info.stories_dir_effective} />
            </Row>
          </div>
          <div class="sgroup">
            <h2>{t("ui.settings.row.repair")}</h2>
            <Row label={t("ui.health.title")} hint={t("ui.settings.row.health_hint")}>
              <button type="button" class="btn small" data-action="open-health" onclick={() => onhealth?.()}>{t("ui.settings.row.open")}<Icon name="ext" size="xs" /></button>
            </Row>
            <Row label={t("ui.settings.row.file")} hint={info.path}></Row>
            <Row label={t("ui.settings.reset")} hint={t("ui.settings.row.reset_hint")}>
              <button type="button" class="btn small danger" data-action="reset-settings" onclick={reset}>{confirmReset ? t("ui.settings.row.reset_confirm") : t("ui.settings.row.reset")}</button>
            </Row>
          </div>
          <div class="sgroup">
            <h2>{t("ui.settings.row.toml_only")}</h2>
            <p class="gd">{t("ui.settings.row.toml_hint")}</p>
            {#each [["poll", "poll_seconds"], ["idle", "idle_threshold_seconds"], ["max_minutes", "voice.max_minutes"]] as [k, key] (k)}
              {@const v = key.split(".").reduce<unknown>((o, p) => (o && typeof o === "object" ? (o as Record<string, unknown>)[p] : undefined), values)}
              <Row label={t(`ui.settings.row.toml_${k}`)}><code class="mono">{key} = {v ?? "–"}</code></Row>
            {/each}
          </div>
        </div>
        <button type="submit" class="sr-only" tabindex="-1">{t("ui.settings.save")}</button>
      </form>

      <div class="savebar" data-testid="savebar">
        <p role="status" class:bad={Object.keys(errors).length > 0}>{tm(status) || t("ui.settings.autosave_short")}</p>
        <button type="button" class="btn small" data-action="save-settings" disabled={saving} onclick={() => { (document.activeElement as HTMLElement | null)?.blur?.(); save(true); }}>{saving ? t("ui.common.saving") : t("ui.settings.save_now")}</button>
      </div>
    {/if}
  </section>
  <aside class="helprail" aria-label={t("ui.settings.help")}>
    <h3>{t("ui.settings.help")}</h3>
    {#each HELP[tab] as [k, file] (k + file)}
      <div class="help"><Icon name="doc" size="sm" /><span>{t(`ui.settings.helpdoc.${k}`)}<small>{file}</small></span></div>
    {/each}
    <p class="why"><b>{t("ui.settings.how_title")}</b><br />{t("ui.settings.how_text")}</p>
  </aside>
</div>

<style>
  .setwrap { display: flex; justify-content: center; gap: 56px; padding: 0 24px 24px; }
  .settings { width: 100%; max-width: 720px; min-width: 0; padding-top: 28px; }
  .settings .lede { display: flex; gap: 6px; align-items: center; }
  .setsearch { display: flex !important; align-items: center; gap: 8px; border: 1px solid var(--rule-2); border-radius: 10px; padding: 0 12px; height: 42px; color: var(--ink-3); margin: 0 !important; }
  .setsearch input { border: 0 !important; background: none !important; outline: none; flex: 1; padding: 0 !important; box-shadow: none !important; font-size: 14px !important; }
  .settabs { margin-top: 10px; }
  .settabs .badge { margin-left: 6px; }
  .where { color: var(--ink-2); }
  .helprail { width: 260px; flex: none; padding-top: 150px; position: sticky; top: var(--top); align-self: flex-start; }
  .helprail h3 { font-size: 14px; margin: 0 0 10px; }
  .help { display: flex; gap: 10px; padding: 8px 0; color: var(--ink-2); font-size: 14px; border-bottom: 1px solid var(--rule); }
  .help small { display: block; color: var(--ink-3); font-family: var(--mono); font-size: 11px; }
  .why { margin-top: 24px; font-size: 13px; color: var(--ink-2); background: var(--bg-2); border-radius: 10px; padding: 14px; line-height: 1.55; }
  .why b { color: var(--ink); }
  /* a solid strip along the bottom edge (not a floating pill): it sits after the last field, so at the end of the page it covers nothing, and mid-page the content scrolls out under it */
  .savebar { position: sticky; bottom: 0; margin: 24px 0 0; justify-content: center; border: 0; border-top: 1px solid var(--rule-2); border-radius: 0; padding: 10px 0; background: var(--paper); }
  .savebar p { margin: 0; font-size: 13.5px; }
  .mono { font-family: var(--mono); font-size: 12.5px; color: var(--ink-2); }
  @media (max-width: 1199px) { .helprail { display: none; } }
  @media (max-width: 560px) { .setwrap { padding: 0 16px 16px; } }
</style>
