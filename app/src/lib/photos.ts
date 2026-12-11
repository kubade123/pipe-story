// 0.13 episode photos: shared helpers for the polaroids, the full-screen viewer and
// the owner's own pictures (placement mirrors pipeline/pipestory/myphotos.py).
import type { Beat, MyPhoto, Photo } from "./types";

/** Pictures the owner may add (no video). */
export const PICTURE_TYPES = ["image/png", "image/jpeg", "image/gif", "image/webp", "image/bmp"];
export const MAX_BYTES = 40 * 1024 * 1024;

const cache = new Map<string, Promise<string>>();

/** Where the pictures come from when the app is not the PC app (the phone fetches them from the PC). */
export type PhotoSize = "thumb" | "full";
export type PhotoLoader = (date: string, kind: "shot" | "mine", file: string, size?: PhotoSize) => Promise<string>;
let loader: PhotoLoader | null = null;
export const setPhotoLoader = (l: PhotoLoader | null) => { loader = l; cache.clear(); };

/** The image of a screenshot or an owner's picture as a URL (a data URL on the PC; cached); null for cards.
 *  `thumb`: a small copy where the source has one (the phone's reader slots), `full` for the viewer. */
export function photoSrc(date: string, p: Photo, size: PhotoSize = "full"): Promise<string> | null {
  if (!date || !p.image || (p.kind !== "shot" && p.kind !== "mine")) return null;
  const key = `${date}/${p.kind}/${p.image}${loader ? `/${size}` : ""}`;
  let hit = cache.get(key);
  if (!hit) {
    const file = p.image.replace(/^shots\//, "");
    hit = loader
      ? (size === "full" ? loader(date, p.kind, file) : loader(date, p.kind, file, size))
      : import("./api").then((api) => (p.kind === "mine" ? api.readMyPhoto(date, p.image!) : api.readShot(date, p.image!)));
    hit.catch(() => cache.delete(key));
    cache.set(key, hit);
  }
  return hit;
}

/** "YYYY-MM-DDTHH:MM" -> "HH:MM" */
export const hhmm = (local: string) => local.slice(11, 16);

/** Minutes after the day start (04:00 -> 0, 03:59 -> 1439). */
export function dayMinute(hm: string, dayStart = "04:00"): number {
  const m = (s: string) => Number(s.slice(0, 2)) * 60 + Number(s.slice(3, 5));
  return (((m(hm) - m(dayStart)) % 1440) + 1440) % 1440;
}

/** The act whose beat holds the time, else the nearest one (the earlier on a tie). */
export function placeByTime(hm: string | null, beats: Pick<Beat, "beat_id" | "start" | "end">[]): string | null {
  const timed = beats.filter((b) => b.start && b.end);
  if (!timed.length) return beats[0]?.beat_id ?? null;
  if (!hm) return timed[0].beat_id;
  const t = dayMinute(hm);
  let best: string | null = null;
  let bestD = Infinity;
  for (const b of [...timed].sort((x, y) => dayMinute(x.start) - dayMinute(y.start))) {
    const s = dayMinute(b.start);
    const e = Math.max(s, dayMinute(b.end));
    const d = t >= s && t <= e ? 0 : Math.min(Math.abs(t - s), Math.abs(t - e));
    if (d < bestD || (d === 0 && bestD === 0)) { best = b.beat_id; bestD = d; }
  }
  return best;
}

/** An owner's picture as a polaroid; its act is kept when it still exists, else by time. */
export function toPhoto(p: MyPhoto, actBeats: Pick<Beat, "beat_id" | "start" | "end">[]): Photo {
  const ok = p.beat_id && actBeats.some((b) => b.beat_id === p.beat_id);
  return {
    beat_id: (ok ? p.beat_id : placeByTime(hhmm(p.taken_local), actBeats)) ?? "",
    kind: "mine", source: "mine", time: hhmm(p.taken_local), big: "", lines: [], caption: p.caption,
    image: p.file, photo_id: p.photo_id, animated: p.animated,
  };
}

/** A stable key for a photo (viewer order, Svelte keys). */
export const photoKey = (p: Photo) => `${p.source}:${p.photo_id ?? p.shot_id ?? `${p.beat_id}/${p.kind}`}`;

/** File -> base64 (no data: prefix). */
export function fileBase64(f: Blob): Promise<string> {
  return new Promise((ok, fail) => {
    const r = new FileReader();
    r.onload = () => ok(String(r.result).replace(/^data:[^,]*,/, ""));
    r.onerror = () => fail(r.error);
    r.readAsDataURL(f);
  });
}

/** Image files of a drop or paste (videos and other files are left out, and counted). */
export function pictureFiles(list: FileList | File[] | null | undefined): { pictures: File[]; other: number } {
  const all = [...(list ?? [])];
  const pictures = all.filter((f) => PICTURE_TYPES.includes(f.type) || (!f.type && /\.(png|jpe?g|gif|webp|bmp)$/i.test(f.name)));
  return { pictures, other: all.length - pictures.length };
}
