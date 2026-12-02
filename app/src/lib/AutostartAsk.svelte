<script lang="ts">
  // 0.17: autostart is on by default; the owner is asked once whether that is fine.
  // The answer (and "asked") is saved in Settings, App, where it can be changed later.
  import Icon from "./Icon.svelte";
  import * as api from "./api";
  import { t } from "./i18n.svelte";

  // `show`: the shell sets it when settings exist and the question was not answered yet
  let { show = $bindable(false) }: { show?: boolean } = $props();
  let error = $state("");

  async function answer(on: boolean) {
    error = "";
    try {
      const c = await api.configShow();
      const values = { ...c.values, app: { ...(c.values.app ?? {}), autostart: on, autostart_asked: true } };
      const r = await api.configSave(values);
      if (r.ok === false) throw new Error("save");
      await api.applyAppSettings().catch(() => null);
      show = false;
    } catch (e) {
      error = String(e);
    }
  }
</script>

{#if show}
  <div class="asknote" role="region" aria-label={t("ui.autostart.title")} data-testid="autostart-ask">
    <Icon name="settings" size="sm" />
    <p><b>{t("ui.autostart.title")}</b> {t("ui.autostart.text")}</p>
    <button type="button" class="btn small primary" data-action="autostart-yes" onclick={() => answer(true)}>{t("ui.autostart.yes")}</button>
    <button type="button" class="btn small" data-action="autostart-no" onclick={() => answer(false)}>{t("ui.autostart.no")}</button>
    {#if error}<p class="err" role="alert">{error}</p>{/if}
  </div>
{/if}

<style>
  .asknote { display: flex; flex-wrap: wrap; align-items: center; gap: 10px 12px; margin: 12px auto 0; max-width: 1040px; width: calc(100% - 32px); box-sizing: border-box; padding: 12px 16px; background: var(--accent-soft); border: 1px solid var(--rule-2); border-radius: 12px; font-size: 14px; }
  .asknote p { flex: 1 1 320px; margin: 0; color: var(--ink-2); }
  .asknote b { color: var(--ink); }
</style>
