<script lang="ts">
  import { untrack } from "svelte";
  import { portfolioDecide, portfolioRollup } from "./api";
  import { msg, t, tm, type Msg } from "../i18n.svelte";
  import type { PortfolioEntry, PortfolioPage, Rollup } from "./types";

  let { page, readonly = false }: { page: PortfolioPage; readonly?: boolean; onchanged?: () => void } = $props();

  // the page is re-mounted (keyed) when it is reloaded: a local copy for optimistic updates
  let entries: PortfolioEntry[] = $state(untrack(() => $state.snapshot(page.entries) as PortfolioEntry[]));
  let editing: string | null = $state(null);
  let form = $state({ title: "", summary: "", skills: "" });
  let saving: string | null = $state(null);
  let error: Msg | string | null = $state(null);
  let rollup: Rollup | null = $state(null);
  let rollupKind: "week" | "month" | null = $state(null);
  let rollupBusy = $state(false);
  let copied: string | null = $state(null);

  const counts = $derived({
    pending: entries.filter((e) => e.status === "pending").length,
    confirmed: entries.filter((e) => e.status === "confirmed").length,
  });

  function shown(e: PortfolioEntry) {
    return e.status === "confirmed" && e.confirmed ? e.confirmed : { title: e.title, summary: e.summary, skills: e.skills, edited: false };
  }

  async function decide(e: PortfolioEntry, decision: "confirm" | "reject" | "undo", edits?: { title: string; summary: string; skills: string[] }) {
    saving = e.candidate_id;
    error = null;
    try {
      await portfolioDecide(page.story_date, e.candidate_id, decision, edits);
      const status = decision === "undo" ? "pending" : decision === "confirm" ? "confirmed" : "rejected";
      entries = entries.map((x) => x.candidate_id !== e.candidate_id ? x : {
        ...x, status,
        confirmed: status === "confirmed" ? { title: edits?.title ?? x.title, summary: edits?.summary ?? x.summary, skills: edits?.skills ?? x.skills, edited: !!edits, decided_at: "" } : undefined,
      });
      editing = null;
      rollup = null;
    } catch (err) {
      error = msg("ui.modes.portfolio.error", { error: err instanceof Error ? err.message : String(err) });
    } finally {
      saving = null;
    }
  }

  function startEdit(e: PortfolioEntry) {
    const s = shown(e);
    form = { title: s.title, summary: s.summary, skills: s.skills.join(", ") };
    editing = e.candidate_id;
  }

  function saveEdit(e: PortfolioEntry) {
    const skills = form.skills.split(",").map((s) => s.trim()).filter(Boolean);
    decide(e, "confirm", { title: form.title.trim(), summary: form.summary.trim(), skills });
  }

  async function loadRollup(kind: "week" | "month") {
    rollupKind = kind;
    rollupBusy = true;
    error = null;
    try {
      rollup = await portfolioRollup(kind, kind === "week" ? page.periods.week : page.periods.month);
    } catch (err) {
      error = msg("ui.modes.portfolio.error", { error: err instanceof Error ? err.message : String(err) });
    } finally {
      rollupBusy = false;
    }
  }

  async function copy(what: string, text: string) {
    try {
      await navigator.clipboard.writeText(text);
      copied = what;
    } catch {
      copied = `${what}-failed`;
    }
    setTimeout(() => (copied = null), 2500);
  }

  function evidence(e: PortfolioEntry): string[] {
    const out: string[] = [];
    if (e.time) out.push(t("ui.modes.portfolio.evidence_time", { time: e.time }));
    if (e.from && e.to) out.push(t("ui.modes.portfolio.evidence_span", { from: e.from, to: e.to }));
    else if (e.at) out.push(t("ui.modes.portfolio.evidence_at", { at: e.at }));
    const sig: Record<string, string> = { push: "pushed", tests: "tests", deploy: "deployed", commit: "committed" };
    for (const s of e.signals ?? []) if (sig[s]) out.push(t(`ui.modes.portfolio.${sig[s]}`));
    return out;
  }
</script>

<p class="mode-meta" data-testid="portfolio-counts">
  {t("ui.modes.portfolio.pending", { count: counts.pending })} · {t("ui.modes.portfolio.confirmed_n", { count: counts.confirmed })}
  {#if page.context.phone_work_time} · {t("ui.modes.portfolio.phone_work", { time: page.context.phone_work_time })}{/if}
</p>
{#if error}<p class="notice err" role="alert">{tm(error)}</p>{/if}

{#if !entries.length}
  <p class="empty">{t("ui.modes.portfolio.none")}</p>
{:else}
  <ul class="entries">
    {#each entries as e (e.candidate_id)}
      {@const s = shown(e)}
      <li class="entry {e.status}" data-testid="pf-entry" data-status={e.status} data-kind={e.kind}>
        <div class="entry-top"><span class="chip kind">{t(`ui.modes.portfolio.kinds.${e.kind}`)}</span>
          {#if e.status === "confirmed"}<span class="ok">{t("ui.modes.portfolio.in_portfolio")}{#if s.edited} · {t("ui.modes.portfolio.edited")}{/if}</span>
          {:else if e.status === "rejected"}<span class="muted">{t("ui.modes.portfolio.rejected")}</span>{/if}
        </div>
        {#if editing === e.candidate_id}
          <form class="entry-form" onsubmit={(ev) => { ev.preventDefault(); saveEdit(e); }}>
            <label>{t("ui.modes.portfolio.f_title")}<input type="text" bind:value={form.title} maxlength="120" required data-testid="pf-title" /></label>
            <label>{t("ui.modes.portfolio.f_summary")}<textarea bind:value={form.summary} rows="3" maxlength="400" data-testid="pf-summary"></textarea></label>
            <label>{t("ui.modes.portfolio.f_skills")}<input type="text" bind:value={form.skills} data-testid="pf-skills" /></label>
            <div class="actions">
              <button type="submit" class="btn primary" disabled={saving === e.candidate_id || !form.title.trim()} data-testid="pf-save">{t("ui.modes.portfolio.save")}</button>
              <button type="button" class="btn" onclick={() => (editing = null)}>{t("ui.modes.portfolio.cancel")}</button>
            </div>
          </form>
        {:else}
          <h3>{s.title}</h3>
          <p>{s.summary}</p>
          {#if s.skills.length}<div class="receipts">{#each s.skills as k (k)}<span class="chip">{k}</span>{/each}</div>{/if}
          {#if evidence(e).length}<p class="evidence">{evidence(e).join(" · ")}</p>{/if}
          {#if !readonly}
            <div class="actions">
              {#if e.status === "pending"}
                <button type="button" class="btn primary" disabled={saving !== null} onclick={() => decide(e, "confirm")} data-testid="pf-confirm">{t("ui.modes.portfolio.confirm")}</button>
                <button type="button" class="btn" disabled={saving !== null} onclick={() => startEdit(e)} data-testid="pf-edit">{t("ui.modes.portfolio.edit")}</button>
                <button type="button" class="btn" disabled={saving !== null} onclick={() => decide(e, "reject")} data-testid="pf-reject">{t("ui.modes.portfolio.reject")}</button>
              {:else}
                {#if e.status === "confirmed"}<button type="button" class="btn" disabled={saving !== null} onclick={() => startEdit(e)}>{t("ui.modes.portfolio.edit")}</button>{/if}
                <button type="button" class="btn" disabled={saving !== null} onclick={() => decide(e, "undo")} data-testid="pf-undo">{t("ui.modes.portfolio.undo")}</button>
              {/if}
            </div>
          {/if}
        {/if}
      </li>
    {/each}
  </ul>
{/if}

{#if !readonly}
  <section class="rollup" aria-labelledby="rollup-h">
    <h2 id="rollup-h" class="mode-h">{t("ui.modes.portfolio.rollup")}</h2>
    <p class="mode-meta">{t("ui.modes.portfolio.rollup_dek")}</p>
    <div class="actions">
      <button type="button" class="btn" aria-pressed={rollupKind === "week"} disabled={rollupBusy} onclick={() => loadRollup("week")} data-testid="rollup-week">{t("ui.modes.portfolio.week")}</button>
      <button type="button" class="btn" aria-pressed={rollupKind === "month"} disabled={rollupBusy} onclick={() => loadRollup("month")} data-testid="rollup-month">{t("ui.modes.portfolio.month")}</button>
    </div>
    {#if rollup}
      {#if !rollup.count}
        <p class="empty" data-testid="rollup-empty">{t("ui.modes.portfolio.rollup_empty")}</p>
      {:else}
        <p class="mode-meta">{t("ui.modes.portfolio.rollup_from", { count: rollup.count, label: rollup.label })}</p>
        <div class="copyblock" data-testid="rollup-bullets">
          <div class="copyhead"><h3>{t("ui.modes.portfolio.bullets")}</h3>
            <button type="button" class="btn" onclick={() => copy("bullets", rollup!.bullets.map((b) => `• ${b}`).join("\n"))}>
              {copied === "bullets" ? t("ui.modes.portfolio.copied") : copied === "bullets-failed" ? t("ui.modes.portfolio.copy_failed") : t("ui.modes.portfolio.copy")}</button></div>
          <ul>{#each rollup.bullets as b, i (i)}<li>{b}</li>{/each}</ul>
        </div>
        <div class="copyblock" data-testid="rollup-linkedin">
          <div class="copyhead"><h3>{t("ui.modes.portfolio.linkedin")}</h3>
            <button type="button" class="btn" onclick={() => copy("linkedin", rollup!.linkedin)} data-testid="copy-linkedin">
              {copied === "linkedin" ? t("ui.modes.portfolio.copied") : copied === "linkedin-failed" ? t("ui.modes.portfolio.copy_failed") : t("ui.modes.portfolio.copy")}</button></div>
          <textarea readonly rows="7" value={rollup.linkedin} aria-label={t("ui.modes.portfolio.linkedin")}></textarea>
        </div>
      {/if}
    {/if}
  </section>
{/if}
