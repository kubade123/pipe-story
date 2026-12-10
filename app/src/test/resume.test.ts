import { describe, expect, it } from "vitest";
import { resumeVisible, type ResumeCardData } from "../lib/resume.svelte";

const card: ResumeCardData = { show: true, today: "2026-11-29", items: [] };

describe("resume card visibility", () => {
  it("shows on a new story day", () => expect(resumeVisible(card, { on: true, dismissed: "2026-11-28" })).toBe(true));
  it("stays closed after 'close for today', until the next story day", () => {
    expect(resumeVisible(card, { on: true, dismissed: "2026-11-29" })).toBe(false);
    expect(resumeVisible({ ...card, today: "2026-11-30" }, { on: true, dismissed: "2026-11-29" })).toBe(true);
  });
  it("respects the setting and an empty card", () => {
    expect(resumeVisible(card, { on: false, dismissed: "" })).toBe(false);
    expect(resumeVisible({ ...card, show: false }, { on: true, dismissed: "" })).toBe(false);
    expect(resumeVisible(null, { on: true, dismissed: "" })).toBe(false);
  });
});
