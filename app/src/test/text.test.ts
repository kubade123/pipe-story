import { describe, expect, it } from "vitest";
import { appColor, markPieces } from "../lib/text";

describe("markPieces", () => {
  it("splits highlights literally and keeps the text intact", () => {
    const p = markPieces("By 10:44 you had read 7 pages on 5 sites and more.", ["7 pages on 5 sites", "missing"]);
    expect(p.map((x) => x.text).join("")).toBe("By 10:44 you had read 7 pages on 5 sites and more.");
    expect(p.filter((x) => x.mark).map((x) => x.text)).toEqual(["7 pages on 5 sites"]);
  });
  it("never produces HTML from data", () => {
    const p = markPieces("<img src=x onerror=alert(1)> hi", ["hi"]);
    expect(p[0]).toEqual({ text: "<img src=x onerror=alert(1)> ", mark: false });
  });
  it("ignores overlapping highlights", () => {
    expect(markPieces("abcdef", ["abcd", "cdef"]).filter((x) => x.mark).length).toBe(1);
  });
});

describe("appColor", () => {
  it("is stable per app and neutral for locked time", () => {
    expect(appColor("Code.exe")).toBe(appColor("code.exe"));
    expect(appColor(null)).toBe("var(--a-idle)");
  });
});
