import { fireEvent, render, screen, waitFor } from "@testing-library/svelte";
import { describe, expect, it } from "vitest";
import SyncBackup from "../lib/settings/SyncBackup.svelte";
import RecoveryPhrase from "../lib/settings/RecoveryPhrase.svelte";
import Restore from "../lib/settings/Restore.svelte";
import { fakeRelay, fakeRestore, fakeUnreadable, type RelayStatus } from "../lib/relay";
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

describe("Sync & backup: problems", () => {
  it("offers Finish and Undo for a restore that stopped halfway", async () => {
    fakeRelay.restore_unfinished = true;
    render(SyncBackup);
    const box = await screen.findByTestId("restore-unfinished");
    expect(box.textContent).toContain(t("ui.restore.unfinished"));
    expect(screen.getByRole("button", { name: t("ui.restore.finish") })).toBeTruthy();
    expect(screen.getByRole("button", { name: t("ui.restore.rollback") })).toBeTruthy();
    // no new restore while this one is open
    expect(screen.queryByRole("button", { name: t("ui.restore.open") })).toBeNull();
    fakeRelay.restore_unfinished = false;
  });

  it("says another PC is the main one and makes this one the main again", async () => {
    const was = fakeRelay.enabled;
    fakeRelay.enabled = true;
    fakeRelay.not_main_ms = Date.now() - 60_000;
    fakeRelay.keyring_problem = true;
    const ok = window.confirm;
    window.confirm = () => true;
    render(SyncBackup);
    await screen.findByTestId("not-main");
    expect(screen.getByText(t("ui.relay.keyring_problem"))).toBeTruthy();
    await fireEvent.click(screen.getByRole("button", { name: t("ui.relay.take_over") }));
    await waitFor(() => expect(screen.queryByTestId("not-main")).toBeNull());
    window.confirm = ok;
    fakeRelay.enabled = was;
    fakeRelay.keyring_problem = false;
  });
});

describe("Sync & backup: old keys and junk claims", () => {
  it("shows an old key held open, a key closed with items dropped, and an ignored junk claim", async () => {
    const now = Date.now();
    Object.assign(fakeRelay, {
      closing: [{ key_id: "aa", waiting: 2, since_ms: now - 3_600_000 }, { key_id: "bb", waiting: 0, since_ms: now }],
      close_warning: { key_id: "cc", dropped: 1, devices: ["Pixel 8"], at_ms: now },
      junk_claim_ms: now,
    });
    render(SyncBackup);
    const held = await screen.findAllByTestId("key-closing");
    expect(held.length).toBe(1); // only the one with items waiting
    expect(screen.getByTestId("close-warning").textContent).toContain("Pixel 8");
    expect(screen.getByTestId("junk-claim")).toBeTruthy();
    Object.assign(fakeRelay, { closing: [], close_warning: null, junk_claim_ms: null });
  });

  it("refuses to take over without the recovery phrase", async () => {
    Object.assign(fakeRelay, { enabled: true, not_main_ms: Date.now(), has_phrase: false });
    const ok = window.confirm;
    window.confirm = () => true;
    render(SyncBackup);
    await screen.findByTestId("not-main");
    await fireEvent.click(screen.getByRole("button", { name: t("ui.relay.take_over") }));
    expect(await screen.findByText(t("ui.relay.err.take_over_phrase"))).toBeTruthy();
    window.confirm = ok;
    Object.assign(fakeRelay, { enabled: false, not_main_ms: null, has_phrase: true });
  });
});

describe("Recovery phrase", () => {
  it("shows 24 words once and keeps them only after 3 are typed back right", async () => {
    const done: (RelayStatus | null)[] = [];
    render(RecoveryPhrase, { ondone: (s: RelayStatus | null) => done.push(s) });
    const list = await screen.findByRole("list", { name: t("ui.recovery.words") });
    expect(list.querySelectorAll("li").length).toBe(24);
    await fireEvent.click(screen.getByRole("button", { name: t("ui.recovery.written") }));
    const boxes = [3, 11, 20].map((n) => screen.getByLabelText(t("ui.recovery.word_n", { n })) as HTMLInputElement);
    const check = screen.getByRole("button", { name: t("ui.recovery.confirm") }) as HTMLButtonElement;
    expect(check.disabled).toBe(true);
    for (const b of boxes) await fireEvent.input(b, { target: { value: "wrong" } });
    await fireEvent.click(check);
    expect(await screen.findByText(t("ui.recovery.err.confirm"))).toBeTruthy();
    expect(done).toEqual([]);
    const words = ["cage", "cage", "absurd"];
    for (const [i, b] of boxes.entries()) await fireEvent.input(b, { target: { value: ` ${words[i].toUpperCase()} ` } });
    await fireEvent.click(check);
    await waitFor(() => expect(done.length).toBe(1));
    expect(done[0]?.phrase_made_ms).toBeTruthy();
  });
});

describe("Restore from Google Drive", () => {
  it("finds the backups, takes the phrase, restores with progress and offers a restart", async () => {
    fakeRestore.stepMs = 5;
    fakeRestore.dataFiles = 3;
    render(Restore);
    const look = await screen.findByRole("button", { name: t("ui.restore.look") });
    await waitFor(() => expect((look as HTMLButtonElement).disabled).toBe(false)); // signed in above
    await fireEvent.click(look);
    const box = await screen.findByLabelText(t("ui.restore.phrase"));
    await fireEvent.input(box, { target: { value: "letter advice cage" } });
    await fireEvent.click(screen.getByRole("button", { name: t("ui.restore.unlock") }));
    expect(await screen.findByText(t("ui.recovery.err.count", { count: 3 }))).toBeTruthy();
    const words = "letter advice cage absurd amount doctor acoustic avoid letter advice cage absurd amount doctor acoustic avoid letter advice cage absurd amount doctor acoustic bless";
    await fireEvent.input(box, { target: { value: words.toUpperCase() } });
    await fireEvent.click(screen.getByRole("button", { name: t("ui.restore.unlock") }));
    await screen.findByText(t("ui.restore.pick"));
    expect(screen.getAllByRole("radio").length).toBe(3);
    expect(screen.queryByTestId("restore-unreadable")).toBeNull();
    // data on this PC: nothing happens without the owner's yes
    const start = screen.getByRole("button", { name: t("ui.restore.start") }) as HTMLButtonElement;
    expect(start.disabled).toBe(true);
    await fireEvent.click(screen.getByRole("checkbox", { name: t("ui.restore.replace") }));
    await fireEvent.click(start);
    expect(await screen.findByText(t("ui.restore.done", { count: 1842 }), { exact: false }, { timeout: 3000 })).toBeTruthy();
    expect(screen.getByRole("button", { name: t("ui.restore.restart") })).toBeTruthy();
  });
});

describe("Restore: backups the phrase cannot open", () => {
  it("says plainly that newer backups cannot be opened", async () => {
    Object.assign(fakeUnreadable, { count: 2, newer: true, newest_ms: Date.now() });
    render(Restore);
    const look = await screen.findByRole("button", { name: t("ui.restore.look") });
    await waitFor(() => expect((look as HTMLButtonElement).disabled).toBe(false));
    await fireEvent.click(look);
    const box = await screen.findByLabelText(t("ui.restore.phrase"));
    const words = "letter advice cage absurd amount doctor acoustic avoid letter advice cage absurd amount doctor acoustic avoid letter advice cage absurd amount doctor acoustic bless";
    await fireEvent.input(box, { target: { value: words } });
    await fireEvent.click(screen.getByRole("button", { name: t("ui.restore.unlock") }));
    const note = await screen.findByTestId("restore-unreadable");
    expect(note.textContent).toContain(t("ui.restore.unreadable_newer", { count: 2, when: "" }).slice(0, 12));
    Object.assign(fakeUnreadable, { count: 0, newer: false, newest_ms: null });
  });
});
