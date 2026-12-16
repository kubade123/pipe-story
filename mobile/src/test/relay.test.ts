// RELAY.md on the phone's Sync screen: route, what waits, Connect Google Drive, the plain error.
import { fireEvent, render, screen } from "@testing-library/svelte";
import { describe, expect, it } from "vitest";
import SyncView from "../lib/SyncView.svelte";
import { getState, type PhoneState, type RelayState } from "../lib/phone";

const relay = (r: Partial<RelayState>): RelayState => ({
  enabled: true, backend: "gdrive", has_key: true, account: "owner@example.com", signed_in: false, route: "lan",
  last_utc: null, error: null, published: true, bad: 0, queued_edits: 0, ...r,
});

async function show(r: RelayState | undefined, extra: Partial<PhoneState> = {}) {
  const st: PhoneState = { ...(await getState()), paired: true, pc_name: "DESKTOP-PS", pc_address: "192.168.1.20:47823", relay: r, ...extra };
  const onstate = (s: PhoneState) => v.rerender({ state: s, onstate });
  const v = render(SyncView, { state: st, onstate });
  return v;
}

describe("phone Sync › relay", () => {
  it("shows nothing about the relay while the PC has it off (older phones too)", async () => {
    await show(undefined);
    expect(screen.queryByTestId("relay")).toBeNull();
    expect(screen.queryByTestId("route")).toBeNull();
    await show(relay({ enabled: false }));
    expect(screen.queryByTestId("relay")).toBeNull();
  });

  it("asks to connect Google Drive with the PC's account, then says it is connected", async () => {
    await show(relay({}));
    expect(screen.getByText("Google account: owner@example.com")).toBeTruthy();
    expect(screen.getByTestId("route").textContent).toBe("Home Wi-Fi (straight to the PC)");
    await fireEvent.click(screen.getByRole("button", { name: "Connect Google Drive" }));
    expect(await screen.findByText("Connected to Google Drive")).toBeTruthy();
  });

  it("away from home: route, waiting changes and a plain error", async () => {
    await show(relay({ signed_in: false, route: "relay", error: "i18n:phone.err.relay_sign_in", queued_edits: 2 }),
      { last_error: "i18n:phone.err.relay_sign_in", notifications: true });
    expect(screen.getByTestId("route").textContent).toBe("Google Drive (away from home)");
    expect(screen.getByTestId("queued").textContent).toBe("0 app sessions · 0 notes · 2 changes");
    expect(screen.getByRole("button", { name: "Connect Google Drive" })).toBeTruthy();
    expect(screen.getByTestId("relay-error").textContent).toBe("Google sign-in expired: connect Google Drive again.");
    expect(screen.getAllByRole("alert")).toHaveLength(1); // not twice
  });

  it("a folder relay on the PC cannot be reached from the phone", async () => {
    await show(relay({ backend: "folder" }));
    expect(screen.getByText(/uses a folder/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Connect Google Drive" })).toBeNull();
  });
});
