// The picker lists, asked from the pipeline once and shared by every picker on the page
// (Privacy, Capture, Storytellers, the wizard). Asked again after a minute, so a newly
// installed program or today's sites show up when Settings is opened again.
import { pickSources } from "../api";
import { mergeApps, mergeSites, type PickItem, type PickSources } from "./pick";

const FRESH_MS = 60_000;
let pending: Promise<PickSources | null> | null = null;
let at = 0;

export const picks = $state<{ src: PickSources | null; loading: boolean; failed: boolean }>({ src: null, loading: false, failed: false });

export function loadPicks(force = false): Promise<PickSources | null> {
  if (pending && !force && Date.now() - at < FRESH_MS) return pending;
  at = Date.now();
  picks.loading = true;
  pending = pickSources()
    .then((s) => {
      picks.src = s;
      picks.failed = false;
      return s;
    })
    .catch(() => {
      picks.failed = true;
      return null;
    })
    .finally(() => {
      picks.loading = false;
    });
  return pending;
}

export function itemsFor(src: PickSources | null, kind: "apps" | "sites", phone = true): PickItem[] {
  if (!src) return [];
  return kind === "apps" ? mergeApps(src.apps, { phone }) : mergeSites(src.sites);
}
