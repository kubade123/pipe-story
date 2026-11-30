// Settings validation, as seen by the owner: which field failed, where it is, and
// how to get there. Pure functions (no Svelte), so a later Settings layout (tabs,
// sub-pages) can reuse them: `summarize()` returns {field, input, section, label,
// message}; `isRequired()` says what the current choices make mandatory.
// The field map (fields.json) is shared with pipeline/tests/test_settings_ui.py, which
// checks that the pipeline never rejects a value the UI does not show.
import map from "./fields.json";
import { t } from "../i18n.svelte";
import type { SettingsValues } from "../settings-types";

interface FieldInfo {
  input: string;
  section: string;
  label: string;
  when?: Record<string, string[]>;
  required?: boolean;
  required_when?: Record<string, string[]>;
}

export const FIELDS = map.fields as Record<string, FieldInfo>;

export interface Problem {
  field: string;
  input: string | null;
  section: string;
  label: string;
  message: string;
}

function get(values: SettingsValues, path: string): unknown {
  return path.split(".").reduce<unknown>((v, k) => (v && typeof v === "object" ? (v as Record<string, unknown>)[k] : undefined), values);
}

function matches(values: SettingsValues, cond?: Record<string, string[]>): boolean {
  return !cond || Object.entries(cond).every(([k, allowed]) => allowed.includes(String(get(values, k) ?? "")));
}

/** Is the field shown for these values (a provider's address only for that provider)? */
export function isShown(field: string, values: SettingsValues): boolean {
  const f = FIELDS[field];
  return !!f && matches(values, f.when);
}

/** Must the field be filled in for the current choices? */
export function isRequired(field: string, values: SettingsValues): boolean {
  const f = FIELDS[field];
  if (!f || !isShown(field, values)) return false;
  return f.required === true || (!!f.required_when && matches(values, f.required_when));
}

/** The pipeline's {field: message} -> what to tell the owner, in page order. */
export function summarize(errors: Record<string, string>, values: SettingsValues): Problem[] {
  const order = Object.keys(FIELDS);
  return Object.entries(errors)
    .map(([field, message]) => {
      const f = FIELDS[field];
      return {
        field,
        input: f && f.input && isShown(field, values) ? f.input : null,
        section: f?.section ?? "file",
        label: f ? t(f.label) : field,
        message,
      };
    })
    .sort((a, b) => (order.indexOf(a.field) + 1 || 999) - (order.indexOf(b.field) + 1 || 999));
}

/** Open any collapsed <details> around the field, scroll to it and focus it. */
export function reveal(input: string | null, doc: Document = document): boolean {
  const el = input ? doc.getElementById(input) : null;
  if (!el) return false;
  for (let p: HTMLElement | null = el.parentElement; p; p = p.parentElement) {
    if (p instanceof HTMLDetailsElement && !p.open) p.open = true;
  }
  el.scrollIntoView?.({ block: "center" });
  (el as HTMLElement).focus?.({ preventScroll: true });
  return true;
}

/** aria-invalid + aria-describedby on every field with an error (the red border and
 *  the ⚠ message come from app.css and FieldError). */
export function markInvalid(errors: Record<string, string>, doc: Document = document): void {
  for (const el of doc.querySelectorAll<HTMLElement>("[data-invalid-by-settings]")) {
    el.removeAttribute("aria-invalid");
    el.removeAttribute("data-invalid-by-settings");
    const d = (el.getAttribute("aria-describedby") ?? "").split(" ").filter((x) => !x.startsWith("err-")).join(" ");
    if (d) el.setAttribute("aria-describedby", d);
    else el.removeAttribute("aria-describedby");
  }
  for (const field of Object.keys(errors)) {
    const id = FIELDS[field]?.input;
    const el = id ? doc.getElementById(id) : null;
    if (!el) continue;
    el.setAttribute("aria-invalid", "true");
    el.setAttribute("data-invalid-by-settings", "");
    const d = (el.getAttribute("aria-describedby") ?? "").split(" ").filter(Boolean);
    el.setAttribute("aria-describedby", [...d, `err-${field}`].join(" "));
  }
}
