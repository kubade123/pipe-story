<script lang="ts">
  import { untrack } from "svelte";
  import { cloudApprove, cloudPreview, llmCheck, llmModels, secretDelete, secretSet } from "../api";
  import type { CloudPreview, ConfigShow, LlmCheck, LlmValues, Provider } from "../settings-types";
  import FieldError from "./FieldError.svelte";
  import Required from "./Required.svelte";
  import type { SettingsValues } from "../settings-types";
  import { msg, t, tm, type Msg } from "../i18n.svelte";
  import { activeTable, normalizeLlm, TABLED, type Tabled } from "./llm";

  let {
    llm = $bindable(),
    info,
    errors = {},
  }: { llm: LlmValues; info: ConfigShow; errors?: Record<string, string> } = $props();

  const PROVIDERS: Provider[] = ["ollama", "openai_compatible", "anthropic", "none"];
  const CLAUDE = [
    { id: "claude-haiku-5-5", key: "haiku", cost: "$0.10 / $0.50", per: "$0.003" },
    { id: "claude-sonnet-5-5", key: "sonnet", cost: "$2 / $10", per: "$0.05" },
    { id: "claude-opus-5-5", key: "opus", cost: "$4 / $20", per: "$0.10" },
  ];
  // 0.10.1: every provider has its own table (settings/llm.ts); old flat values move there
  untrack(() => {
    llm = normalizeLlm(llm);
  });
  const cur = $derived(activeTable(llm));
  /** change one setting of the selected provider only */
  function set(k: "base_url" | "model" | "api_key_env" | "effort", v: string) {
    const p = llm.provider;
    if (!(TABLED as readonly string[]).includes(p)) return;
    llm[p as Tabled] = { ...(llm[p as Tabled] ?? {}), [k]: v };
  }
  const claudeCost = $derived.by(() => {
    const c = CLAUDE.find((x) => x.id === cur.model);
    return c ? t("ui.storyteller.cost", { cost: c.cost, per: c.per }) : "";
  });
  const isCloud = $derived(llm.provider === "openai_compatible" || llm.provider === "anthropic");
  const needsUrl = $derived(llm.provider === "ollama" || llm.provider === "openai_compatible");
  const keyProvider = $derived(isCloud ? llm.provider : null);

  let models: string[] = $state([]);
  let modelsMsg = $state("");
  let test: LlmCheck | null = $state(null);
  let testing = $state(false);
  let key = $state("");
  let keyMsg: Msg | string = $state("");
  let keyStored = $state(false);
  let preview: CloudPreview | null = $state(null);
  let approved = $state(false);
  let busy = $state("");

  $effect(() => {
    keyStored = !!(keyProvider && info.api_key_stored?.[keyProvider]);
    approved = info.cloud?.approved ?? false;
  });

  /** Switch providers: each keeps its own address and model (nothing is copied over). */
  function choose(p: Provider) {
    llm = normalizeLlm({ ...llm, provider: p });
    models = [];
    modelsMsg = "";
    test = null;
    preview = null;
    if (needsUrl) refreshModels();
  }

  async function refreshModels() {
    busy = "models";
    try {
      const r = await llmModels(llm);
      models = r.models;
      modelsMsg = r.message;
    } catch (e) {
      modelsMsg = String(e);
    } finally {
      busy = "";
    }
  }

  async function runTest() {
    testing = true;
    test = null;
    try {
      test = await llmCheck(llm);
    } catch (e) {
      test = { ok: false, code: 1, message: String(e) };
    } finally {
      testing = false;
    }
  }

  async function saveKey() {
    if (!keyProvider || !key.trim()) return;
    const r = await secretSet(keyProvider, key.trim()).catch((e) => ({ ok: false, message: String(e) }));
    keyMsg = r.ok ? msg("ui.storyteller.key_saved") : r.message ?? msg("ui.storyteller.key_failed");
    if (r.ok) {
      keyStored = true;
      key = "";
    }
  }

  async function removeKey() {
    if (!keyProvider) return;
    await secretDelete(keyProvider).catch(() => null);
    keyStored = false;
    keyMsg = msg("ui.storyteller.key_removed");
  }

  async function showPreview() {
    busy = "preview";
    try {
      preview = await cloudPreview();
    } catch (e) {
      preview = { provider: llm.provider, base_url: cur.base_url ?? "", is_cloud: true, approved: false, date: null, payload: null, message: String(e) };
    } finally {
      busy = "";
    }
  }

  async function approve() {
    await cloudApprove();
    approved = true;
  }
</script>

<fieldset class="group">
  <legend>{t("ui.storyteller.legend")}</legend>
  <div class="choices" id="llm-provider" tabindex="-1" role="radiogroup" aria-label={t("ui.storyteller.legend")}>
    {#each PROVIDERS as p (p)}
      <label class="choice" class:on={llm.provider === p}>
        <input type="radio" name="provider" value={p} checked={llm.provider === p} onchange={() => choose(p)} />
        <b>{t(`ui.storyteller.provider.${p}`)}</b><span>{t(`ui.storyteller.provider.${p}_hint`)}</span>
      </label>
    {/each}
  </div>
  <FieldError {errors} name="llm.provider" />

  {#if needsUrl}
    <label for="llm-url">{t("ui.storyteller.address")}<Required field="llm.base_url" values={{ llm } as unknown as SettingsValues} /></label>
    <input id="llm-url" type="url" bind:value={() => cur.base_url ?? "", (v) => set("base_url", v)} onchange={refreshModels} placeholder={llm.provider === "ollama" ? "http://localhost:11434" : "http://localhost:20128/v1"} />
    {#if llm.provider === "openai_compatible"}<p class="hint">{t("ui.storyteller.router_hint")}</p>{/if}
    <FieldError {errors} name="llm.base_url" />
  {/if}

  {#if llm.provider === "anthropic"}
    <label for="llm-claude">{t("ui.storyteller.model")}</label>
    <select id="llm-claude" bind:value={() => cur.model ?? "", (v) => set("model", v)}>
      {#each CLAUDE as c (c.id)}<option value={c.id}>{t(`ui.storyteller.claude.${c.key}`)}</option>{/each}
      {#if cur.model && !CLAUDE.some((c) => c.id === cur.model)}<option value={cur.model}>{cur.model}</option>{/if}
    </select>
    {#if claudeCost}<p class="hint">{claudeCost}</p>{/if}
    <FieldError {errors} name="llm.model" />
    <label for="llm-effort">{t("ui.storyteller.effort")}</label>
    <select id="llm-effort" bind:value={() => cur.effort || "medium", (v) => set("effort", v)}>
      {#each ["low", "medium", "high", "xhigh", "max"] as e (e)}<option value={e}>{t(`ui.storyteller.effort_${e}`)}</option>{/each}
    </select>
    <FieldError {errors} name="llm.effort" />
    <!-- the official Claude API needs no address; a custom endpoint (a company proxy) is optional -->
    <details class="endpoint" open={!!cur.base_url || !!errors["llm.base_url"]} data-testid="claude-endpoint">
      <summary>{t("ui.storyteller.endpoint")}</summary>
      <label for="llm-url">{t("ui.storyteller.endpoint_label")}</label>
      <input id="llm-url" type="url" bind:value={() => cur.base_url ?? "", (v) => set("base_url", v)} placeholder="https://api.anthropic.com" />
      <p class="hint">{t("ui.storyteller.endpoint_hint")}</p>
      <FieldError {errors} name="llm.base_url" />
    </details>
  {:else if llm.provider !== "none"}
    <label for="llm-model">{t("ui.storyteller.model")}<Required field="llm.model" values={{ llm } as unknown as SettingsValues} /></label>
    <div class="row">
      <input id="llm-model" list="llm-model-list" bind:value={() => cur.model ?? "", (v) => set("model", v)} placeholder={t("ui.storyteller.model_ph")} />
      <datalist id="llm-model-list">{#each models as m (m)}<option value={m}></option>{/each}</datalist>
      {#if needsUrl}<button type="button" class="btn" onclick={refreshModels} disabled={busy === "models"}>{busy === "models" ? t("ui.common.loading") : t("ui.storyteller.load_list")}</button>{/if}
    </div>
    {#if modelsMsg}<p class="hint">{modelsMsg}</p>{/if}
    <FieldError {errors} name="llm.model" />
  {/if}

  {#if keyProvider}
    <label for="llm-key">{t("ui.storyteller.api_key")}</label>
    {#if keyStored}<p class="hint ok-text">{t("ui.storyteller.key_stored")} <button type="button" class="linkish" onclick={removeKey}>{t("ui.storyteller.key_remove")}</button></p>{/if}
    <div class="row">
      <input id="llm-key" type="password" autocomplete="off" bind:value={key} placeholder={keyStored ? t("ui.storyteller.key_replace_ph") : llm.provider === "openai_compatible" ? t("ui.storyteller.key_optional_ph") : "sk-ant-…"} />
      <button type="button" class="btn" onclick={saveKey} disabled={!key.trim()}>{t("ui.storyteller.key_save")}</button>
    </div>
    {#if keyMsg}<p class="hint">{tm(keyMsg)}</p>{/if}
    <details>
      <summary>{t("ui.storyteller.env_instead")}</summary>
      <label for="llm-env">{t("ui.storyteller.env_name")}</label>
      <input id="llm-env" bind:value={() => cur.api_key_env ?? "", (v) => set("api_key_env", v)} placeholder={llm.provider === "anthropic" ? "ANTHROPIC_API_KEY" : "OPENAI_API_KEY"} />
      <FieldError {errors} name="llm.api_key_env" />
    </details>

    <label class="toggle"><input type="checkbox" bind:checked={llm.allow_cloud} /> {t("ui.storyteller.allow_cloud")}</label>
    <p class="hint">{t("ui.storyteller.allow_cloud_hint")}</p>
    {#if llm.allow_cloud}
      <div class="approval">
        {#if approved}
          <p class="ok-text">{t("ui.storyteller.approved")}</p>
        {:else}
          <p>{t("ui.storyteller.before_first")}</p>
          <button type="button" class="btn" onclick={showPreview} disabled={busy === "preview"}>{busy === "preview" ? t("ui.storyteller.preparing") : t("ui.storyteller.show_payload")}</button>
          {#if preview}
            {#if preview.payload}
              <p class="hint">{t("ui.storyteller.payload_for", { date: preview.date })}</p>
              <!-- svelte-ignore a11y_no_noninteractive_tabindex (scrollable: keyboard users need focus to scroll) -->
              <pre class="payload" tabindex="0" aria-label={t("ui.storyteller.payload_aria")}>{JSON.stringify(preview.payload, null, 1)}</pre>
              <button type="button" class="btn primary" onclick={approve}>{t("ui.storyteller.approve")}</button>
            {:else}
              <p class="hint">{preview.message}</p>
            {/if}
          {/if}
        {/if}
      </div>
    {/if}
  {/if}

  <div class="row">
    <button type="button" class="btn" data-action="test-llm" onclick={runTest} disabled={testing}>{testing ? t("ui.storyteller.testing") : t("ui.storyteller.test")}</button>
    {#if test}<p class="result" class:good={test.ok} class:bad={!test.ok} role="status">{test.ok ? "✓ " : "✗ "}{test.message}</p>{/if}
  </div>
</fieldset>
