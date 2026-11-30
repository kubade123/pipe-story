<script lang="ts">
  import { cloudApprove, cloudPreview, llmCheck, llmModels, secretDelete, secretSet } from "../api";
  import type { CloudPreview, ConfigShow, LlmCheck, LlmValues, Provider } from "../settings-types";
  import FieldError from "./FieldError.svelte";

  let {
    llm = $bindable(),
    info,
    errors = {},
  }: { llm: LlmValues; info: ConfigShow; errors?: Record<string, string> } = $props();

  const PROVIDERS: { id: Provider; label: string; hint: string }[] = [
    { id: "ollama", label: "Ollama (on this PC)", hint: "Private and free. Needs Ollama from ollama.com and about 8 GB of free memory." },
    { id: "openai_compatible", label: "9router / OpenAI-compatible", hint: "9router, OpenAI, Gemini, OpenRouter or Groq. Sends the day's summary to that service." },
    { id: "anthropic", label: "Claude (Anthropic API)", hint: "Best prose. Sends the day's summary to Anthropic; needs an API key." },
    { id: "none", label: "No LLM (template episodes)", hint: "Nothing is sent anywhere; episodes use a simple built-in template." },
  ];
  const CLAUDE = [
    { id: "claude-haiku-5-5", label: "Claude Haiku 5.5: cheapest, good for testing", cost: "$0.10 / $0.50 per million tokens, about $0.003 per episode" },
    { id: "claude-sonnet-5-5", label: "Claude Sonnet 5.5: recommended", cost: "$2 / $10 per million tokens, about $0.05 per episode" },
    { id: "claude-opus-5-5", label: "Claude Opus 5.5: most capable", cost: "$4 / $20 per million tokens, about $0.10 per episode" },
  ];
  const claudeCost = $derived(CLAUDE.find((c) => c.id === llm.model)?.cost ?? "");
  const isCloud = $derived(llm.provider === "openai_compatible" || llm.provider === "anthropic");
  const needsUrl = $derived(llm.provider === "ollama" || llm.provider === "openai_compatible");
  const keyProvider = $derived(isCloud ? llm.provider : null);

  let models: string[] = $state([]);
  let modelsMsg = $state("");
  let test: LlmCheck | null = $state(null);
  let testing = $state(false);
  let key = $state("");
  let keyMsg = $state("");
  let keyStored = $state(false);
  let preview: CloudPreview | null = $state(null);
  let approved = $state(false);
  let busy = $state("");

  $effect(() => {
    keyStored = !!(keyProvider && info.api_key_stored?.[keyProvider]);
    approved = info.cloud?.approved ?? false;
  });

  function choose(p: Provider) {
    const d = info.provider_defaults?.[p];
    llm = { ...llm, provider: p, base_url: p === "anthropic" || p === "none" ? "" : d?.base_url ?? "", model: d?.model ?? "" };
    if (p === "anthropic") {
      llm.model = "claude-haiku-5-5";
      llm.effort = llm.effort || "medium";
    }
    if (p === "openai_compatible") llm.base_url = "http://localhost:20128/v1";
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
    keyMsg = r.ok ? "Saved in Windows Credential Manager (not in the settings file)." : r.message ?? "Could not save the key.";
    if (r.ok) {
      keyStored = true;
      key = "";
    }
  }

  async function removeKey() {
    if (!keyProvider) return;
    await secretDelete(keyProvider).catch(() => null);
    keyStored = false;
    keyMsg = "Key removed.";
  }

  async function showPreview() {
    busy = "preview";
    try {
      preview = await cloudPreview();
    } catch (e) {
      preview = { provider: llm.provider, base_url: llm.base_url ?? "", is_cloud: true, approved: false, date: null, payload: null, message: String(e) };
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
  <legend>Storyteller</legend>
  <div class="choices" role="radiogroup" aria-label="Storyteller">
    {#each PROVIDERS as p (p.id)}
      <label class="choice" class:on={llm.provider === p.id}>
        <input type="radio" name="provider" value={p.id} checked={llm.provider === p.id} onchange={() => choose(p.id)} />
        <b>{p.label}</b><span>{p.hint}</span>
      </label>
    {/each}
  </div>
  <FieldError {errors} name="llm.provider" />

  {#if needsUrl}
    <label for="llm-url">Address</label>
    <input id="llm-url" type="url" bind:value={llm.base_url} onchange={refreshModels} placeholder={llm.provider === "ollama" ? "http://localhost:11434" : "http://localhost:20128/v1"} />
    {#if llm.provider === "openai_compatible"}<p class="hint">9router: http://localhost:20128/v1 (check it runs at http://localhost:20128/dashboard).</p>{/if}
    <FieldError {errors} name="llm.base_url" />
  {/if}

  {#if llm.provider === "anthropic"}
    <label for="llm-claude">Model</label>
    <select id="llm-claude" bind:value={llm.model}>
      {#each CLAUDE as c (c.id)}<option value={c.id}>{c.label}</option>{/each}
      {#if llm.model && !CLAUDE.some((c) => c.id === llm.model)}<option value={llm.model}>{llm.model}</option>{/if}
    </select>
    {#if claudeCost}<p class="hint">{claudeCost} (a rewrite after a failed fact check costs the same again).</p>{/if}
    <FieldError {errors} name="llm.model" />
    <label for="llm-effort">Effort</label>
    <select id="llm-effort" bind:value={llm.effort}>
      <option value="low">Low: fastest, cheapest</option>
      <option value="medium">Medium (default)</option>
      <option value="high">High</option>
      <option value="xhigh">Extra high</option>
      <option value="max">Max: slowest, most thorough</option>
    </select>
    <FieldError {errors} name="llm.effort" />
  {:else if llm.provider !== "none"}
    <label for="llm-model">Model</label>
    <div class="row">
      <input id="llm-model" list="llm-model-list" bind:value={llm.model} placeholder="model name" />
      <datalist id="llm-model-list">{#each models as m (m)}<option value={m}></option>{/each}</datalist>
      {#if needsUrl}<button type="button" class="btn" onclick={refreshModels} disabled={busy === "models"}>{busy === "models" ? "Loading…" : "Load list"}</button>{/if}
    </div>
    {#if modelsMsg}<p class="hint">{modelsMsg}</p>{/if}
    <FieldError {errors} name="llm.model" />
  {/if}

  {#if keyProvider}
    <label for="llm-key">API key</label>
    {#if keyStored}<p class="hint ok-text">A key is saved in Windows Credential Manager. <button type="button" class="linkish" onclick={removeKey}>Remove it</button></p>{/if}
    <div class="row">
      <input id="llm-key" type="password" autocomplete="off" bind:value={key} placeholder={keyStored ? "paste a new key to replace it" : llm.provider === "openai_compatible" ? "optional for 9router" : "sk-ant-…"} />
      <button type="button" class="btn" onclick={saveKey} disabled={!key.trim()}>Save key</button>
    </div>
    {#if keyMsg}<p class="hint">{keyMsg}</p>{/if}
    <details>
      <summary>Use an environment variable instead</summary>
      <label for="llm-env">Environment variable name</label>
      <input id="llm-env" bind:value={llm.api_key_env} placeholder="ANTHROPIC_API_KEY" />
      <FieldError {errors} name="llm.api_key_env" />
    </details>

    <label class="toggle"><input type="checkbox" bind:checked={llm.allow_cloud} /> Allow sending the day's summary to this service</label>
    <p class="hint">Only scrubbed summaries (apps, site names, times, totals) are sent; never screenshots, raw URLs or passwords. The first time, you approve the exact data below.</p>
    {#if llm.allow_cloud}
      <div class="approval">
        {#if approved}
          <p class="ok-text">Approved for this service.</p>
        {:else}
          <p>Before the first episode is sent, look at exactly what would leave this PC.</p>
          <button type="button" class="btn" onclick={showPreview} disabled={busy === "preview"}>{busy === "preview" ? "Preparing…" : "Show what would be sent"}</button>
          {#if preview}
            {#if preview.payload}
              <p class="hint">Data for {preview.date} (save your settings first if you changed the storyteller):</p>
              <!-- svelte-ignore a11y_no_noninteractive_tabindex (scrollable: keyboard users need focus to scroll) -->
              <pre class="payload" tabindex="0" aria-label="Exact data that would be sent">{JSON.stringify(preview.payload, null, 1)}</pre>
              <button type="button" class="btn primary" onclick={approve}>I approve sending this kind of data</button>
            {:else}
              <p class="hint">{preview.message}</p>
            {/if}
          {/if}
        {/if}
      </div>
    {/if}
  {/if}

  <div class="row">
    <button type="button" class="btn" onclick={runTest} disabled={testing}>{testing ? "Testing…" : "Test connection"}</button>
    {#if test}<p class="result" class:good={test.ok} class:bad={!test.ok} role="status">{test.ok ? "✓ " : "✗ "}{test.message}</p>{/if}
  </div>
</fieldset>
