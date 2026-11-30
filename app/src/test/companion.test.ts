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
    expect(screen.getByText(/local network only \(192\.168\.1\.20:47823\)/)).toBeTruthy();
    await fireEvent.click(box);
    expect(screen.queryByText(/pipestory-pair:v1/)).toBeNull();
  });
});
