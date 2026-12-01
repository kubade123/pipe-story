// 0.16 pause for PC + phone on the phone: PC + phone / phone only / PC only, Resume, old PC.
import { fireEvent, render, screen } from "@testing-library/svelte";
import { describe, expect, it } from "vitest";
import PausePanel from "../lib/PausePanel.svelte";
import { getState, pair, setPause, type PhoneState } from "../lib/phone";

describe("phone Settings › Pause", () => {
  it("pauses the PC only, then resumes both", async () => {
    await pair("pipestory-pair:v1?h=192.168.1.20&p=47823&f=AA&s=x");
    await setPause("both", false);
    const onstate = (s: PhoneState) => r.rerender({ state: s, onstate });
    const r = render(PausePanel, { state: await getState(), onstate });
    expect(screen.getByRole("radio", { name: "PC + phone" }).getAttribute("aria-checked")).toBe("true");
    await fireEvent.click(screen.getByRole("radio", { name: "PC only" }));
    await fireEvent.click(screen.getByRole("button", { name: "Pause until resumed" }));
    expect((await screen.findByTestId("pause-line")).textContent).toBe("PC paused until you resume · phone recording");
    await fireEvent.click(screen.getByRole("button", { name: "Resume" }));
    expect((await screen.findByTestId("pause-line")).textContent).toBe("PC recording · phone recording");
  });

  it("with a PC before 0.16 only the phone pauses, and the app says so", async () => {
    const st = { ...(await getState()), paired: true, pc_pause: null, pc_pause_supported: false };
    render(PausePanel, { state: st, onstate: () => {} });
    expect(screen.getByTestId("pause-old-pc")).toBeTruthy();
    expect(screen.queryByRole("radio")).toBeNull();
    expect(screen.getByTestId("pause-line").textContent).toBe("phone recording");
  });
});
