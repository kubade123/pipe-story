import { fireEvent, render, screen, waitFor } from "@testing-library/svelte";
import { describe, expect, it } from "vitest";
import SyncBackup from "../lib/settings/SyncBackup.svelte";
import { t } from "../lib/i18n.svelte";

// Settings › Sync & backup on the browser stand-in (lib/relay.ts): connect, turn on, see the last sync.
describe("Sync & backup", () => {
  it("connects Google, then turns the relay on and shows the last sync and backup", async () => {
    render(SyncBackup);
    const connect = await screen.findByRole("button", { name: t("ui.relay.connect") });
    const toggle = screen.getByRole("checkbox", { name: t("ui.relay.enable") }) as HTMLInputElement;
    expect(toggle.disabled).toBe(true); // nothing to sync through yet
    await fireEvent.click(connect);
    await screen.findByText(t("ui.relay.connected_as", { email: "you@gmail.com" }));
    await waitFor(() => expect(toggle.disabled).toBe(false));
    await fireEvent.click(toggle);
    await screen.findByText(t("ui.relay.last_backup"));
    expect(screen.getByText(t("ui.relay.last_sync"))).toBeTruthy();
    expect(screen.getByRole("button", { name: t("ui.relay.sync_now") })).toBeTruthy();
    expect(screen.getByRole("button", { name: t("ui.relay.backup_now") })).toBeTruthy();
    expect(screen.getByText(t("ui.relay.what_private"))).toBeTruthy();
  });
});
