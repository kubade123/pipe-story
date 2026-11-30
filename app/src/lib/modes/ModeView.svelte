<script lang="ts">
  import BalanceView from "./BalanceView.svelte";
  import DataView from "./DataView.svelte";
  import LearnerView from "./LearnerView.svelte";
  import PortfolioView from "./PortfolioView.svelte";
  import { t } from "../i18n.svelte";
  import type { BalancePage, DataPage, LearnerPage, ModePage, PortfolioPage } from "./types";

  let { page, readonly = false, busy = false, onrewrite, onchanged }: {
    page: ModePage; readonly?: boolean; busy?: boolean; onrewrite?: () => void; onchanged?: () => void;
  } = $props();

  const writer = $derived(page.validation_status === "template" || !page.model || page.model === "template"
    ? t("ui.modes.writer_template") : t("ui.modes.writer_model", { model: page.model }));
</script>

<article class="col modepage" data-testid="mode-page-{page.mode}" lang={page.language}>
  <header class="hero mode-hero">
    <div class="eyebrow">{#if page.episode_no}<b>{t("story.md.episode", { n: page.episode_no })}</b>{" · "}{/if}{page.date_label}</div>
    <h1>{t(`ui.modes.${page.mode}.title`)}</h1>
    <p class="dek">{t(`ui.modes.${page.mode}.dek`)}</p>
    {#if page.notes_used || page.softened}
      <p class="mode-meta">{#if page.notes_used}{t("ui.modes.notes_used", { count: page.notes_used })}{/if}{#if page.softened}{" "}{t("ui.modes.softened")}{/if}</p>
    {/if}
    {#if readonly}<p class="notice">{t("ui.modes.readonly")}</p>{/if}
  </header>

  {#if page.mode === "data"}
    <DataView page={page as DataPage} />
  {:else if page.mode === "portfolio"}
    <PortfolioView page={page as PortfolioPage} {readonly} {onchanged} />
  {:else if page.mode === "learner"}
    <LearnerView page={page as LearnerPage} {readonly} {onchanged} />
  {:else if page.mode === "balance"}
    <BalanceView page={page as BalancePage} />
  {/if}

  <footer class="mode-foot">
    {#if page.validation_status === "template" && page.fallback_reason}<div>{t("ui.modes.template_reason", { reason: page.fallback_reason })}</div>{/if}
    <div>{t("ui.modes.footer", { writer, status: page.validation_status, secrets: page.secrets_sent })}</div>
    {#if onrewrite}
      <button type="button" class="btn" disabled={busy} onclick={onrewrite} data-testid="mode-regenerate">{busy ? t("ui.modes.regenerating") : t("ui.modes.regenerate")}</button>
    {/if}
  </footer>
</article>
