// 0.15 music on the phone: off by default, an explainer, then notification access.
import { fireEvent, render, screen, waitFor } from "@testing-library/svelte";
import { describe, expect, it } from "vitest";
import PhoneSettings from "../lib/PhoneSettings.svelte";
import { getState, type PhoneState } from "../lib/phone";

describe("phone Settings › Music", () => {
  it("is off by default and asks for notification access only when turned on", async () => {
    const onstate = (s: PhoneState) => r.rerender({ state: s, onstate });
    const r = render(PhoneSettings, { state: await getState(), onstate });
    const toggle = screen.getByTestId("music-toggle") as HTMLInputElement;
    expect(toggle.checked).toBe(false);
    expect(screen.getByTestId("phone-music").textContent).toContain("Off by default");
    expect(screen.queryByTestId("music-access")).toBeNull();
    await fireEvent.click(toggle);
    expect((await screen.findByTestId("music-access")).dataset.on).toBe("false");
    expect(screen.getByTestId("phone-music").textContent).toContain("never reads, keeps or sends your notifications");
    await fireEvent.click(screen.getByRole("button", { name: "Allow notification access" }));
    expect((await screen.findByTestId("music-access")).dataset.on).toBe("true");
    expect(screen.getByTestId("collected").textContent).toContain("with Music on: the song, artist, album and app");
  });
});

describe("phone Settings › daily reminder (0.17)", () => {
  it("is on at 21:00 by default; the time changes and it can be switched off", async () => {
    const onstate = (s: PhoneState) => r.rerender({ state: s, onstate });
    const r = render(PhoneSettings, { state: await getState(), onstate });
    expect((screen.getByTestId("nudge-toggle") as HTMLInputElement).checked).toBe(true);
    const time = screen.getByTestId("nudge-time") as HTMLInputElement;
    expect(time.value).toBe("21:00");
    await fireEvent.change(time, { target: { value: "20:30" } });
    expect(((await screen.findByTestId("nudge-time")) as HTMLInputElement).value).toBe("20:30");
    await fireEvent.click(screen.getByTestId("nudge-toggle"));
    await waitFor(() => expect(screen.queryByTestId("nudge-time")).toBeNull());
  });
});
