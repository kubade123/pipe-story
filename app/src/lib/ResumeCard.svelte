<script lang="ts">
  // Home card "Terakhir lo di sini": what you were doing in your last hour of the last active
  // day. Rows come from the pipeline (scrubbed, denylists applied); every Open button acts on
  // click only; a file or folder only has one when its real path is known.
  import Icon from "./Icon.svelte";
  import { fmtDate, t } from "./i18n.svelte";
  import { dismissResume, openTarget, resumeCard, resumePrefs, resumeVisible, type ResumeCardData } from "./resume.svelte";

  let card: ResumeCardData | null = $state(null);
  let failed = $state(false);

  $effect(() => {
    if (!resumePrefs.on) return;
    let live = true;
    Promise.resolve().then(() => resumeCard()).then((c) => { if (live) card = c; }).catch(() => { if (live) card = null; });
    return () => { live = false; };
  });

  const visible = $derived(resumeVisible(card, resumePrefs));

  async function open(kind: "url" | "path", target: string) {
    failed = false;
    try {
      await openTarget(kind, target);
    } catch {
      failed = true;
    }
  }
  const openAll = async () => {
    for (const s of card?.sites ?? []) await open("url", s.url);
  };
</script>

{#if visible && card}
  <section class="resume" data-testid="resume-card" aria-label={t("ui.lastseen.title")}>
    <header>
      <div>
        <h2>{t("ui.lastseen.title")}</h2>
        {#if card.date && card.ended}<p class="since">{t("ui.lastseen.since", { day: fmtDate(card.date, { weekday: "long", day: "numeric", month: "short" }), time: card.ended })}</p>{/if}
      </div>
      <button type="button" class="close" data-action="resume-dismiss" onclick={() => dismissResume(card!.today)}>{t("ui.lastseen.dismiss")}</button>
    </header>

    {#if card.items?.length}
      <h3>{t("ui.lastseen.projects")}</h3>
      <ul data-testid="resume-items">
        {#each card.items as i (i.kind + i.name)}
          <li>
            <span class="what"><b>{i.name}</b><span class="k">{t(`ui.lastseen.kind_${i.kind}`)} · {i.app}</span></span>
            {#if i.path}<button type="button" class="btn small" data-action="resume-open" onclick={() => open("path", i.path!)}>{t("ui.lastseen.open")}</button>{/if}
          </li>
        {/each}
      </ul>
    {/if}

    {#if card.sites?.length}
      <h3>{t("ui.lastseen.sites")}
        <button type="button" class="btn small" data-action="resume-open-all" onclick={openAll}><Icon name="share" size="xs" />{t("ui.lastseen.open_all")}</button>
      </h3>
      <ul data-testid="resume-sites">
        {#each card.sites as s (s.url)}
          <li>
            <span class="what"><b>{s.title || s.domain}</b><span class="k">{s.domain}</span></span>
            <button type="button" class="btn small" data-action="resume-open" onclick={() => open("url", s.url)}>{t("ui.lastseen.open")}</button>
          </li>
        {/each}
      </ul>
    {/if}

    {#if card.apps?.length}
      <h3>{t("ui.lastseen.apps")}</h3>
      <p class="apps" data-testid="resume-apps">{#each card.apps as a (a.key)}<span>{a.name}</span>{/each}</p>
    {/if}

    {#if card.next_time}
      <p class="next" data-testid="resume-next"><span class="k">{t("ui.lastseen.next")}</span> {card.next_time}</p>
    {/if}
    {#if failed}<p class="err" role="alert">{t("ui.lastseen.open_failed")}</p>{/if}
  </section>
{/if}

<style>
  .resume { background: var(--accent-soft); border-radius: 12px; padding: 18px 20px 16px; margin: 18px 0 4px; color: var(--ink); }
  header { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; }
  h2 { margin: 0; font-size: 17px; font-weight: 600; }
  .since { margin: 2px 0 0; font-size: 13px; color: var(--ink-2); }
  h3 { display: flex; align-items: center; justify-content: space-between; margin: 16px 0 6px; font-size: 12px; font-weight: 600; letter-spacing: .04em; text-transform: uppercase; color: var(--ink-2); }
  ul { list-style: none; margin: 0; padding: 0; }
  li { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 7px 0; border-top: 1px solid var(--rule); }
  li:first-child { border-top: 0; }
  .what { display: grid; min-width: 0; }
  .what b { font-size: 15px; font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .k { font-size: 12.5px; color: var(--ink-2); }
  .apps { display: flex; flex-wrap: wrap; gap: 6px; margin: 0; }
  .apps span { background: var(--paper); border-radius: 999px; padding: 3px 11px; font-size: 13px; }
  .next { margin: 16px 0 0; font-size: 14px; }
  .next .k { font-weight: 600; margin-right: 4px; }
  .close { background: none; border: 0; padding: 2px 0; font-size: 13px; color: var(--ink-2); cursor: pointer; white-space: nowrap; }
  .close:hover { color: var(--ink); text-decoration: underline; }
  .err { margin: 10px 0 0; font-size: 13px; color: var(--a-3); }
  h3 .btn { text-transform: none; letter-spacing: 0; font-weight: 500; }
</style>
