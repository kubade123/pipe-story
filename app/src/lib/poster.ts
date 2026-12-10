// Poster episode (0.24): the look of each genre, title wrapping and the credits line.
// The genre and tagline come from the pipeline (episode.poster); this only draws them.
import { tl } from "./i18n.svelte";
import type { CastMember, Poster } from "./types";

export const GENRES = ["thriller", "comedy", "drama", "action", "mystery", "horror", "slice_of_life", "documentary"] as const;
export type Genre = (typeof GENRES)[number];

export interface GenreLook {
  /** background gradient (top, bottom) and the colour a photo is toned to (dark, light) */
  bg: [string, string];
  duo: [string, string];
  accent: string;
  /** text colour on the poster; `light` genres have a pale background and dark text */
  ink: string;
  light: boolean;
  font: string;
  weight: number;
  italic: boolean;
  upper: boolean;
  /** letter spacing as a fraction of the font size */
  track: number;
  /** title tilt in degrees */
  tilt: number;
  /** how wide a title letter is, as a fraction of the font size (for wrapping) */
  wide: number;
  /** size of the small lines (a handwriting font runs small) */
  fs: number;
}

const SANS = "'Arial Narrow', 'Helvetica Neue', Arial, sans-serif";
const SERIF = "Georgia, 'Times New Roman', serif";
const HAND = "Caveat, 'Segoe Print', 'Bradley Hand', cursive";
const MONO = "'Courier New', Consolas, monospace";

export const LOOKS: Record<Genre, GenreLook> = {
  thriller: { bg: ["#16303c", "#070e13"], duo: ["#06141b", "#7fb3c4"], accent: "#f2c14e", ink: "#f4f7f8", light: false, font: SANS, weight: 800, italic: false, upper: true, track: 0.12, tilt: 0, wide: 0.74, fs: 1 },
  comedy: { bg: ["#ffd24d", "#ff7a59"], duo: ["#9a3412", "#fff1b8"], accent: "#2b1a00", ink: "#2b1a00", light: true, font: "'Trebuchet MS', 'Arial Rounded MT Bold', Verdana, sans-serif", weight: 900, italic: false, upper: false, track: 0, tilt: -4, wide: 0.64, fs: 1 },
  drama: { bg: ["#4a2038", "#150911"], duo: ["#1a0a12", "#d9b99b"], accent: "#e8cfae", ink: "#fbf4ec", light: false, font: SERIF, weight: 400, italic: true, upper: false, track: 0.01, tilt: 0, wide: 0.5, fs: 1 },
  action: { bg: ["#c2261b", "#1b0905"], duo: ["#1b0905", "#ffb000"], accent: "#ffb000", ink: "#fff8ec", light: false, font: SANS, weight: 900, italic: true, upper: true, track: 0.04, tilt: -3, wide: 0.72, fs: 1 },
  mystery: { bg: ["#262a5c", "#0a0b1d"], duo: ["#080a1c", "#8fb2ff"], accent: "#9fbcff", ink: "#eef2ff", light: false, font: SERIF, weight: 700, italic: false, upper: true, track: 0.18, tilt: 0, wide: 0.8, fs: 1 },
  horror: { bg: ["#3b0606", "#050505"], duo: ["#050505", "#d11a1a"], accent: "#ff3b30", ink: "#fbeeee", light: false, font: SERIF, weight: 800, italic: false, upper: true, track: 0.08, tilt: 0, wide: 0.76, fs: 1 },
  slice_of_life: { bg: ["#f6e2c4", "#b5d3bf"], duo: ["#6b5a44", "#fbf1e0"], accent: "#a8482c", ink: "#3a2f26", light: true, font: HAND, weight: 600, italic: false, upper: false, track: 0, tilt: -2, wide: 0.46, fs: 1.3 },
  documentary: { bg: ["#2b3b44", "#5d7165"], duo: ["#1b262c", "#dcd7c0"], accent: "#e6dfc3", ink: "#f6f3e8", light: false, font: MONO, weight: 700, italic: false, upper: true, track: 0.04, tilt: 0, wide: 0.66, fs: 1 },
};

export const asGenre = (g: string | null | undefined): Genre | null => ((GENRES as readonly string[]).includes(g ?? "") ? (g as Genre) : null);

/** Greedy word wrap by estimated width; the last line is cut with an ellipsis when it does not fit. */
export function wrap(text: string, maxChars: number, maxLines: number): string[] {
  const words = text.trim().split(/\s+/).filter(Boolean);
  const lines: string[] = [];
  let cur = "";
  for (const w of words) {
    if (cur && (cur + " " + w).length > maxChars) {
      lines.push(cur);
      cur = w;
    } else cur = cur ? cur + " " + w : w;
  }
  if (cur) lines.push(cur);
  if (lines.length > maxLines) {
    const kept = lines.slice(0, maxLines);
    kept[maxLines - 1] = kept[maxLines - 1].replace(/[\s.,;:!?-]*$/, "") + "…";
    return kept;
  }
  return lines;
}

/** The largest font size (in viewBox units) at which the title fits `width` in at most `maxLines` lines. */
export function fitTitle(text: string, width: number, maxLines: number, wide: number, max: number, min: number): { size: number; lines: string[] } {
  for (let size = max; size >= min; size -= 2) {
    const chars = Math.floor(width / (size * wide));
    const lines = wrap(text, chars, maxLines + 1);
    if (lines.length <= maxLines && lines.every((l) => l.length <= chars + 1)) return { size, lines };
  }
  return { size: min, lines: wrap(text, Math.floor(width / (min * wide)), maxLines) };
}

/** "Starring You, with ClickHouse as the villain" / "Dibintangi Lo, dengan ClickHouse sebagai villain". */
export function credits(cast: Pick<CastMember, "name" | "role">[], lang: string): string {
  const S = tl(lang);
  const hero = cast.find((c) => c.role === "hero")?.name ?? S("story.template.you");
  const rest = cast
    .filter((c) => c.role !== "hero")
    .slice(0, 2)
    .map((c) => S("ui.poster.as", { name: c.name, role: S(`ui.poster.role.${c.role}`) }));
  return rest.length ? S("ui.poster.starring_with", { hero, rest: rest.join(", ") }) : S("ui.poster.starring", { hero });
}

export type { Poster };

/** Draws a poster `<svg>` onto a canvas and returns the PNG as a data URL (the "Save poster" file). */
export async function svgToPng(svg: SVGSVGElement, width = 1200): Promise<string> {
  const vb = svg.viewBox.baseVal;
  const height = Math.round((width * vb.height) / vb.width);
  const clone = svg.cloneNode(true) as SVGSVGElement;
  clone.setAttribute("width", String(width));
  clone.setAttribute("height", String(height));
  clone.removeAttribute("style");
  const xml = new XMLSerializer().serializeToString(clone);
  const img = new Image();
  await new Promise<void>((ok, fail) => {
    img.onload = () => ok();
    img.onerror = () => fail(new Error("the poster could not be drawn"));
    img.src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(xml);
  });
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  canvas.getContext("2d")!.drawImage(img, 0, 0, width, height);
  return canvas.toDataURL("image/png");
}
