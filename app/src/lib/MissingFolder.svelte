<script lang="ts">
  // location.json points to a data folder that is not there (a drive that was unplugged, a
  // folder that was renamed). The app never makes a new empty folder and never shows the
  // first-run wizard for this; the owner retries, chooses the folder, or (after a confirm)
  // starts fresh in the default folder.
  import { dataFolderState, dataFolderUse, dataFolderUseDefault, pickFolder, type DataFolderState } from "./api";
  import { msg, t, tm, type Msg } from "./i18n.svelte";

  let { info, onfixed }: { info: DataFolderState; onfixed: () => void } = $props();
  let busy = $state(false);
  let confirm = $state(false);
  let error: Msg | string = $state("");

  async function retry() {
    busy = true;
    error = "";
    try {
      const s = await dataFolderState();
      if (s.missing) error = msg("ui.missing.still");
      else onfixed();
    } catch (e) {
      error = msg("ui.missing.failed", { error: String(e) });
    } finally {
      busy = false;
    }
  }

  async function choose() {
    const p = await pickFolder().catch(() => null);
    if (!p) return;
    await apply(() => dataFolderUse(p));
  }

  async function apply(fn: () => Promise<void>) {
    busy = true;
    error = "";
    try {
      await fn();
      onfixed();
    } catch (e) {
      error = msg("ui.missing.failed", { error: String(e) });
    } finally {
      busy = false;
    }
  }
</script>

<section class="missing" data-testid="missing-folder" role="alert">
  <h1>{t("ui.missing.title")}</h1>
  <p>{t("ui.missing.text", { path: info.path })}</p>
  <div class="actions">
    <button type="button" class="btn primary" data-action="missing-retry" disabled={busy} onclick={retry}>{t("ui.missing.retry")}</button>
    <button type="button" class="btn" data-action="missing-choose" disabled={busy} onclick={choose}>{t("ui.missing.choose")}</button>
    {#if !confirm}
      <button type="button" class="btn" data-action="missing-default" disabled={busy} onclick={() => (confirm = true)}>{t("ui.missing.use_default")}</button>
    {/if}
  </div>
  {#if confirm}
    <div class="confirm" data-testid="missing-confirm">
      <p>{t("ui.missing.confirm", { path: info.default_path })}</p>
      <div class="actions">
        <button type="button" class="btn danger" data-action="missing-default-yes" disabled={busy} onclick={() => apply(dataFolderUseDefault)}>{t("ui.missing.confirm_yes")}</button>
        <button type="button" class="btn" data-action="missing-default-no" disabled={busy} onclick={() => (confirm = false)}>{t("ui.missing.cancel")}</button>
      </div>
    </div>
  {/if}
  {#if error}<p class="notice err" role="status" data-testid="missing-error">{tm(error)}</p>{/if}
</section>

<style>
  .missing { max-width: 560px; margin: 56px auto; }
  h1 { font-size: 26px; margin: 0 0 12px; }
  p { color: var(--ink-2); line-height: 1.5; }
  .actions { display: flex; flex-wrap: wrap; gap: 10px; margin: 18px 0; }
  .confirm { border: 1px solid var(--rule-2); border-radius: 12px; padding: 4px 16px; background: var(--accent-soft); }
</style>
