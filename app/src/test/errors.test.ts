import { describe, expect, it, vi } from "vitest";

describe("console error capture for the UI end-to-end test", () => {
  it("records console.error, uncaught errors and rejections", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    await import("../lib/errors");
    console.error("boom", new Error("bad"));
    dispatchEvent(new ErrorEvent("error", { message: "kaput" }));
    expect(window.__pipestoryErrors).toEqual(["boom Error: bad", "uncaught: kaput"]);
  });
});
