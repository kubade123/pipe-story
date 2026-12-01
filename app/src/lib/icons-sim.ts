// Simulated icons for the browser demo and the tests (never in the real app, which
// reads the PC's own icons): a made-up colored glyph per app or site, so screenshots
// show what lists look like with real icons. Some keys get none on purpose, to show
// the letter tile that stays when the PC has no icon.

const COLORS = [
  ["#3b82f6", "#1e40af"], ["#f43f5e", "#9f1239"], ["#10b981", "#065f46"], ["#f59e0b", "#b45309"],
  ["#8b5cf6", "#5b21b6"], ["#06b6d4", "#155e75"], ["#ec4899", "#9d174d"], ["#64748b", "#1e293b"],
];
const GLYPHS = [
  '<circle cx="24" cy="24" r="9" fill="#fff"/>',
  '<path d="M15 32 24 14 33 32Z" fill="#fff"/>',
  '<rect x="15" y="15" width="18" height="18" rx="3" fill="none" stroke="#fff" stroke-width="4"/>',
  '<path d="M14 24h20M24 14v20" stroke="#fff" stroke-width="5" stroke-linecap="round"/>',
  '<path d="M16 30c4-14 12-14 16 0" fill="none" stroke="#fff" stroke-width="4" stroke-linecap="round"/>',
  '<circle cx="24" cy="24" r="10" fill="none" stroke="#fff" stroke-width="4"/><circle cx="24" cy="24" r="3" fill="#fff"/>',
];

function hash(s: string): number {
  let h = 2166136261;
  for (const c of s.toLowerCase()) h = Math.imul(h ^ c.charCodeAt(0), 16777619) >>> 0;
  return h;
}

/** A simulated icon, or null for the keys that show the letter-tile fallback. */
export function simIcon(key: string): string | null {
  const h = hash(key);
  if (/terminal|\[|^\*|outlook/i.test(key)) return null; // these stay letter tiles in the demo
  const [a, b] = COLORS[h % COLORS.length];
  const g = GLYPHS[(h >>> 4) % GLYPHS.length];
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 48 48"><defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="${a}"/><stop offset="1" stop-color="${b}"/></linearGradient></defs><rect width="48" height="48" rx="11" fill="url(#g)"/>${g}</svg>`;
  return `data:image/svg+xml;base64,${btoa(svg)}`;
}

export async function simIcons(q: { apps: string[]; names: string[]; sites: string[] }) {
  const pick = (xs: string[]) => Object.fromEntries(xs.map((x) => [x, simIcon(x)]).filter((e): e is [string, string] => !!e[1]));
  return { apps: pick(q.apps), names: pick(q.names), sites: pick(q.sites) };
}
