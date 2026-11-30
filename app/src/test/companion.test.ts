import { fireEvent, render, screen } from "@testing-library/svelte";
import { describe, expect, it } from "vitest";
import PhoneCompanion from "../lib/settings/PhoneCompanion.svelte";

describe("Settings → Phone companion", () => {
  it("is off by default and shows a one-time pairing code when turned on", async () => {
    render(PhoneCompanion);
    const box = (await screen.findByRole("checkbox", { name: /android phone/i })) as HTMLInputElement;
    expect(box.checked).toBe(false);
    expect(screen.queryByText(/pipestory-pair:v1/)).toBeNull();
    await fireEvent.click(box);
    expect(await screen.findByText(/pipestory-pair:v1\?h=192\.168\.1\.20/)).toBeTruthy();
    expect(screen.getByText(/works once and expires in 10 minutes/)).toBeTruthy();
    // reachability: a Public network and a missing firewall rule are shown with their one-click fixes
    expect(await screen.findByText("Windows treats this network as Public")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Open network settings" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Repair Windows Firewall" })).toBeTruthy();
    expect(screen.getByText("No phone has reached this PC yet")).toBeTruthy();
    await fireEvent.click(box);
    expect(screen.queryByText(/pipestory-pair:v1/)).toBeNull();
  });
});
