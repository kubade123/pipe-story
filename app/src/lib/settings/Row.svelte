<script lang="ts">
  // 0.9 Settings row: title (+ Required) and a one-line description on the left, the
  // control on the right; `wide` puts the control under the text (long inputs, lists).
  import type { Snippet } from "svelte";
  import type { SettingsValues } from "../settings-types";
  import FieldError from "./FieldError.svelte";
  import Required from "./Required.svelte";

  let { label, hint = "", for: forId = "", field = "", values = null, errors = {}, wide = false, testid = "", children }: {
    label: string; hint?: string; for?: string; field?: string; values?: SettingsValues | null;
    errors?: Record<string, string>; wide?: boolean; testid?: string; children?: Snippet;
  } = $props();
</script>

<div class="srow" class:wide data-testid={testid || undefined}>
  <div class="tx">
    {#if forId}<label class="st" for={forId}>{label}{#if field && values}<Required {field} {values} />{/if}</label>
    {:else}<span class="st">{label}</span>{/if}
    {#if hint}<p class="sd">{hint}</p>{/if}
    {#if field}<FieldError {errors} name={field} />{/if}
  </div>
  {#if children}<div class="val">{@render children()}</div>{/if}
</div>
