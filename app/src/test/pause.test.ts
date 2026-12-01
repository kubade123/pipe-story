import { describe, expect, it } from "vitest";
import { anyPaused, pauseLine } from "../lib/pause";
import type { CollectorState } from "../lib/settings-types";

const base: CollectorState = { running: true, exe: "c", log: "l" };

describe("pause line (0.16)", () => {
  it("says what is paused on each side", () => {
    const at = new Date(new Date().setHours(15, 30, 0, 0)).toISOString();
    expect(anyPaused(base)).toBe(false);
    expect(pauseLine({ ...base, paused: true, paused_until: at })).toBe("PC paused until 15:30 · phone recording");
    expect(pauseLine({ ...base, phone_paused: true })).toBe("PC recording · phone paused until you resume");
    expect(anyPaused({ ...base, phone_paused: true })).toBe(true);
  });
});
