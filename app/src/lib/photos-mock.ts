// Browser stand-in for `pipestory photos mine|add|caption|move|delete|dismiss` (0.13):
// simulated pictures only (drawn SVGs), kept in memory. With `?configured` the demo
// day 2026-11-29 has two of the owner's pictures and two Xbox Game Bar suggestions.
import type { MyPhoto, MyPhotos, PhotoSuggestion } from "./types";

const svg = (body: string, w = 1200, h = 800) =>
  `data:image/svg+xml;utf8,${encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${w} ${h}" width="${w}" height="${h}">${body}</svg>`)}`;

/** Simulated pictures: a lunch table, a chart on a screen, two game screenshots. */
export const SIM = {
  lunch: svg(`<defs><linearGradient id="s" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#f6d7a7"/><stop offset="1" stop-color="#d9894a"/></linearGradient></defs>
    <rect width="1200" height="800" fill="url(#s)"/><rect y="520" width="1200" height="280" fill="#7a4a2a"/>
    <ellipse cx="420" cy="560" rx="190" ry="70" fill="#fff"/><ellipse cx="420" cy="548" rx="130" ry="44" fill="#f1c04f"/><circle cx="380" cy="540" r="26" fill="#c8452c"/><circle cx="455" cy="552" r="20" fill="#5c9b3a"/>
    <ellipse cx="820" cy="590" rx="170" ry="62" fill="#fff"/><ellipse cx="820" cy="580" rx="112" ry="38" fill="#e7e1cf"/><rect x="960" y="380" width="70" height="200" rx="14" fill="#9fd3e6" opacity=".85"/>
    <circle cx="980" cy="160" r="60" fill="#fff4d6"/>`),
  chart: svg(`<rect width="1200" height="800" fill="#1d2230"/><rect x="60" y="60" width="1080" height="600" rx="10" fill="#0f131c"/>
    <path d="M120 600 L120 120 M120 600 L1080 600" stroke="#4b5468" stroke-width="3"/>
    <path d="M130 160 C 260 190, 330 330, 450 400 S 700 520, 820 548 S 1000 572, 1070 576" fill="none" stroke="#4cc39b" stroke-width="7"/>
    <path d="M130 200 C 280 240, 380 380, 520 450 S 760 540, 1070 560" fill="none" stroke="#efbb45" stroke-width="5" stroke-dasharray="14 10"/>
    <rect x="60" y="690" width="1080" height="60" rx="8" fill="#2d3444"/><rect x="90" y="708" width="260" height="24" rx="5" fill="#4b5468"/>`),
  game1: svg(`<defs><linearGradient id="g" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#18264a"/><stop offset="1" stop-color="#6a3c8c"/></linearGradient></defs>
    <rect width="1600" height="900" fill="url(#g)"/><path d="M0 700 L300 480 L520 640 L820 380 L1120 620 L1360 470 L1600 650 L1600 900 L0 900Z" fill="#241433"/>
    <circle cx="1250" cy="200" r="90" fill="#ffe7a3"/><rect x="40" y="40" width="360" height="34" rx="6" fill="#000" opacity=".45"/><rect x="48" y="48" width="250" height="18" rx="4" fill="#e54b4b"/>
    <path d="M760 640 l40 -90 l40 90 z" fill="#4cc39b"/>`, 1600, 900),
  game2: svg(`<rect width="1600" height="900" fill="#0d3b2e"/><rect y="560" width="1600" height="340" fill="#1f6b3a"/>
    <rect x="620" y="300" width="360" height="260" fill="#8a5a3c"/><path d="M600 300 L800 170 L1000 300Z" fill="#b2483a"/>
    <rect x="1240" y="40" width="320" height="120" rx="10" fill="#000" opacity=".5"/><circle cx="1300" cy="100" r="30" fill="#efbb45"/>`, 1600, 900),
};

const configured = typeof location !== "undefined" && new URLSearchParams(location.search).has("configured");
const MAX = 12;
type Day = { photos: MyPhoto[]; files: Map<string, string>; suggestions: (PhotoSuggestion & { src: string })[] };
const days = new Map<string, Day>();
let seq = 0;

function day(date: string): Day {
  let d = days.get(date);
  if (!d) {
    d = { photos: [], files: new Map(), suggestions: [] };
    days.set(date, d);
    if (configured && date === "2026-11-29") {
      const add = (file: string, src: string, at: string, beat: string, caption: string, w: number, h: number, source: MyPhoto["source"]) => {
        d!.files.set(file, src);
        d!.photos.push({ photo_id: file.split(".")[0], file, source, taken_local: `${date}T${at}`, taken_from: "exif", beat_id: beat, placed_by: "time", caption, width: w, height: h, animated: false });
      };
      add("mine-00000000a001.jpg", SIM.lunch, "12:20", "2026-11-29-interlude", "Lunch with the team, not YouTube", 1200, 800, "file");
      add("mine-00000000a002.png", SIM.chart, "16:30", "2026-11-29-breakthrough", "", 1200, 800, "paste");
      d.suggestions = [
        { name: "Skyrunner 2026-11-29 21-14-03.png", taken_local: `${date}T21:14`, thumb: SIM.game1, src: SIM.game1 },
        { name: "Skyrunner 2026-11-29 21-40-51.png", taken_local: `${date}T21:40`, thumb: SIM.game2, src: SIM.game2 },
      ];
    }
  }
  return d;
}

const listing = (date: string): MyPhotos => {
  const d = day(date);
  return {
    date, max: MAX, gamebar: true,
    photos: [...d.photos].sort((a, b) => a.taken_local.localeCompare(b.taken_local)),
    suggestions: d.photos.length < MAX ? d.suggestions.map(({ name, taken_local, thumb }) => ({ name, taken_local, thumb })) : [],
  };
};

function put(d: Day, date: string, src: string, source: MyPhoto["source"], at: string, beat: string | null) {
  if (d.photos.length >= MAX) return { ok: false, error: "ui.photos.err_full" };
  const id = `mine-${(++seq).toString(16).padStart(12, "0")}`;
  const file = `${id}.${src.startsWith("data:image/gif") ? "gif" : src.startsWith("data:image/png") ? "png" : "jpg"}`;
  d.files.set(file, src);
  const p: MyPhoto = { photo_id: id, file, source, taken_local: `${date}T${at}`, taken_from: "file", beat_id: beat, placed_by: beat ? "owner" : "time", caption: "", width: 0, height: 0, animated: file.endsWith(".gif") };
  d.photos.push(p);
  return { ok: true, photo: p };
}

export function photosMock(args: string[], stdin?: string): unknown {
  const sub = args[1];
  const opt = (k: string) => { const i = args.indexOf(k); return i > 0 ? args[i + 1] : undefined; };
  const date = opt("--date") ?? "";
  const d = day(date);
  const find = () => d.photos.find((p) => p.photo_id === opt("--id"));
  if (sub === "mine") return listing(date);
  if (sub === "add") {
    const name = opt("--gamebar");
    if (name) {
      const s = d.suggestions.find((x) => x.name === name);
      if (!s) return { ok: false, error: "ui.photos.err_gone" };
      d.suggestions = d.suggestions.filter((x) => x !== s);
      const r = put(d, date, s.src, "gamebar", s.taken_local.slice(11), null);
      if (r.photo) r.photo.beat_id = null;
      return r;
    }
    const raw = (stdin ?? "").trim();
    const head = atob(raw.slice(0, 16));
    const mime = head.startsWith("GIF8") ? "image/gif" : head.startsWith("\x89PNG") ? "image/png" : head.startsWith("\xff\xd8") ? "image/jpeg" : head.trimStart().startsWith("<") ? "image/svg+xml" : "";
    if (!mime) return { ok: false, error: "ui.photos.err_not_picture" };
    const now = new Date();
    return put(d, date, `data:${mime};base64,${raw}`, (opt("--source") as MyPhoto["source"]) ?? "file", now.toTimeString().slice(0, 5), opt("--beat") ?? null);
  }
  if (sub === "caption") {
    const p = find();
    if (p) p.caption = (stdin ?? "").split(/\s+/).filter(Boolean).join(" ").slice(0, 140);
    return p ? { ok: true, photo: p } : { ok: false, error: "ui.photos.err_gone" };
  }
  if (sub === "move") {
    const p = find();
    if (p) { p.beat_id = opt("--beat") ?? null; p.placed_by = p.beat_id ? "owner" : "time"; }
    return p ? { ok: true, photo: p } : { ok: false, error: "ui.photos.err_gone" };
  }
  if (sub === "delete") {
    const p = find();
    if (p) d.photos = d.photos.filter((x) => x !== p);
    return { ok: !!p };
  }
  if (sub === "dismiss") {
    d.suggestions = d.suggestions.filter((x) => x.name !== opt("--gamebar"));
    return { ok: true };
  }
  return { ok: true };
}

export async function photoMock(date: string, file: string): Promise<string> {
  if (file.startsWith("sim:") && file.slice(4) in SIM) return SIM[file.slice(4) as keyof typeof SIM];  // the demo moments' pictures
  const src = day(date).files.get(file);
  if (!src) throw new Error("no such picture");
  return src;
}
