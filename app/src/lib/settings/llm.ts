// 0.10.1 (owner's bug: "http://localhost:11434 always comes back after I chose Claude"):
// each storyteller provider keeps its own settings, as in pipestory.toml
// ([llm.ollama], [llm.openai_compatible], [llm.anthropic]; narrator/providers.py), so
// switching providers never shows or sends another provider's address. Values in the
// old flat shape ({provider, base_url, model, ...}) are moved into the table of the
// provider they were saved for, like the pipeline's migrate_llm.
import type { LlmValues, ProviderTable, Provider } from "../settings-types";

export const TABLED = ["ollama", "openai_compatible", "anthropic"] as const;
export type Tabled = (typeof TABLED)[number];
export const PROVIDER_KEYS = ["base_url", "model", "api_key_env", "effort"] as const;

export const TABLE_DEFAULTS: Record<Tabled, ProviderTable> = {
  ollama: { base_url: "http://localhost:11434", model: "llama3.1:8b" },
  openai_compatible: { base_url: "http://localhost:20128/v1", model: "", api_key_env: "" },
  anthropic: { model: "claude-haiku-5-5", effort: "medium", api_key_env: "", base_url: "" },
};

const isTabled = (p: string): p is Tabled => (TABLED as readonly string[]).includes(p);

/** An address that cannot be this provider's (Claude only speaks https): dropped. */
export function usableUrl(p: Provider | string, url: unknown): string {
  const u = String(url ?? "").trim();
  if (p === "anthropic" && !/^https:\/\//i.test(u)) return "";
  return p === "none" ? "" : u;
}

/** Flat keys -> the provider's table; every table present (with its defaults). */
export function normalizeLlm(llm: LlmValues | undefined): LlmValues {
  const src = { ...(llm ?? { provider: "ollama" }) } as LlmValues & Record<string, unknown>;
  const p = (src.provider || "ollama") as Provider;
  const flat: ProviderTable = {};
  for (const k of PROVIDER_KEYS) {
    if (k in src && typeof src[k] !== "object") {
      if (src[k] !== "" && src[k] != null) flat[k] = String(src[k]);
      delete src[k];
    }
  }
  if ("base_url" in flat) flat.base_url = usableUrl(p, flat.base_url);
  const out = { ...src, provider: p } as LlmValues;
  for (const t of TABLED) {
    const have = (src[t] && typeof src[t] === "object" ? src[t] : {}) as ProviderTable;
    out[t] = { ...TABLE_DEFAULTS[t], ...(t === p ? flat : {}), ...have };
  }
  return out;
}

/** The selected provider's own settings (an empty object for "No LLM"). */
export function activeTable(llm: LlmValues): ProviderTable {
  return isTabled(llm.provider) ? (llm[llm.provider] ?? {}) : {};
}
