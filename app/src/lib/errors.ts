// Collects console errors, uncaught errors and unhandled promise rejections in
// window.__pipestoryErrors. The UI end-to-end test (tools/ui-e2e) reads and
// clears this list after every step and fails on any entry. Imported first in
// main.ts so it is in place before the app mounts.
declare global {
  interface Window {
    __pipestoryErrors?: string[];
  }
}

const list: string[] = (window.__pipestoryErrors = window.__pipestoryErrors ?? []);
const push = (s: string) => {
  if (list.length < 200) list.push(s.slice(0, 1000));
};
const original = console.error.bind(console);
console.error = (...args: unknown[]) => {
  push(args.map((a) => (a instanceof Error ? `${a.name}: ${a.message}` : String(a))).join(" "));
  original(...args);
};
addEventListener("error", (e) => push(`uncaught: ${e.message}${e.filename ? ` (${e.filename}:${e.lineno})` : ""}`));
addEventListener("unhandledrejection", (e) => push(`unhandled rejection: ${String((e as PromiseRejectionEvent).reason)}`));

export {};
