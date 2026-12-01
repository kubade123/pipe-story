import { fireEvent, render, screen } from "@testing-library/svelte";
import { describe, expect, it } from "vitest";
import PhoneUpdate from "../lib/PhoneUpdate.svelte";
import { pu, phoneNotes } from "../lib/update-state.svelte";
import { busy, pct, type PhoneUpdateState } from "../lib/updates";
import { setLang } from "$shared/i18n.svelte";

const base = (over: Partial<PhoneUpdateState> = {}): PhoneUpdateState => ({
  auto: true, channel: "preview", current: "0.9.0", current_code: 900, last_check_utc: "2026-12-02T09:15:00Z", last_error: null,
  available: { version: "0.9.1", version_code: 901, notes: { en: "- Faster sync", id: "- Sinkron lebih cepat" } },
  snoozed: false, stage: "idle", received: 0, total: 0, error: null, can_install: true, install_status: null, ...over,
});

describe("phone updates", () => {
  it("progress and busy states", () => {
    expect(pct(base({ received: 25, total: 100 }))).toBe(25);
    expect(pct(base())).toBe(0);
    expect(busy(base({ stage: "downloading" }))).toBe(true);
    expect(busy(base({ stage: "needs_permission" }))).toBe(false);
    expect(busy(null)).toBe(false);
  });
  it("notes in the phone language", () => {
    setLang("id");
    expect(phoneNotes(base())).toEqual(["Sinkron lebih cepat"]);
    setLang("en");
    expect(phoneNotes(base())).toEqual(["Faster sync"]);
  });
  it("banner: version, What's new, Later", async () => {
    setLang("en");
    pu.s = base();
    pu.hidden = false;
    render(PhoneUpdate, { kind: "banner" });
    expect(screen.getByText("Update available: PipeStory 0.9.1")).toBeTruthy();
    await fireEvent.click(screen.getByText("What's new"));
    expect(screen.getByText("Faster sync")).toBeTruthy();
    await fireEvent.click(screen.getByText("Later"));
    expect(screen.queryByTestId("update-banner")).toBeNull();
  });
  it("explains the one-time Install unknown apps step", () => {
    setLang("en");
    pu.s = base({ stage: "needs_permission", can_install: false });
    render(PhoneUpdate, { kind: "banner" });
    const p = screen.getByTestId("update-permission").textContent ?? "";
    expect(p).toContain("One-time step");
    expect(p).toContain("Allow from this source");
  });
  it("a refused download says why", () => {
    setLang("id");
    pu.s = base({ stage: "error", error: "i18n:phone.updates.err.signer" });
    render(PhoneUpdate, { kind: "banner" });
    expect(screen.getByTestId("update-error").textContent).toContain("tidak ditandatangani dengan kunci PipeStory");
  });
  it("settings card: toggle, channel, what is sent", () => {
    setLang("en");
    pu.s = base({ auto: false, available: null });
    render(PhoneUpdate, { kind: "settings" });
    expect((document.getElementById("upd-auto") as HTMLInputElement).checked).toBe(false);
    expect(screen.getByTestId("phone-updates").textContent).toContain("Nothing about you is sent");
    expect(screen.getByTestId("update-uptodate").textContent).toContain("0.9.0");
  });
});
