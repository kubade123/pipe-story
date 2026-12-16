// Sleep and steps (Health Connect): off by default, an explainer, then the read permissions.
import { fireEvent, render, screen } from "@testing-library/svelte";
import { describe, expect, it } from "vitest";
import PhoneSettings from "../lib/PhoneSettings.svelte";
import { getState, type PhoneState } from "../lib/phone";

describe("phone Settings › Sleep and steps", () => {
  it("is off by default and asks for access only when turned on", async () => {
    const onstate = (s: PhoneState) => r.rerender({ state: s, onstate });
    const r = render(PhoneSettings, { state: await getState(), onstate });
    const toggle = screen.getByTestId("health-toggle") as HTMLInputElement;
    expect(toggle.checked).toBe(false);
    expect(screen.queryByTestId("health-access")).toBeNull();
    await fireEvent.click(toggle);
    expect((await screen.findByTestId("health-access")).dataset.on).toBe("false");
    await fireEvent.click(screen.getByRole("button", { name: "Allow sleep and steps" }));
    expect((await screen.findByTestId("health-access")).dataset.on).toBe("true");
    expect(screen.getByTestId("collected").textContent).toContain("steps per hour, from Health Connect");
  });

  it("shows only a note on a phone without Health Connect", async () => {
    render(PhoneSettings, { state: { ...(await getState()), health_status: "absent" }, onstate: () => {} });
    expect(screen.getByTestId("health-absent")).toBeTruthy();
    expect(screen.queryByTestId("health-toggle")).toBeNull();
  });
});
