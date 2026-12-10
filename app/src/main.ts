import "./lib/errors";
import { mount } from "svelte";
import "./app.css";
import App from "./App.svelte";
import QuickNote from "./lib/QuickNote.svelte";
import { applyTheme } from "./lib/theme.svelte";
import { resolve, setLang } from "./lib/i18n.svelte";

// the quick-note window (src-tauri/src/quicknote.rs) is this same page with ?quicknote=1
const quick = new URLSearchParams(location.search).has("quicknote");
if (quick) {
  let theme: "system" | "light" | "dark" = "system";
  try { theme = (localStorage.getItem("pipestory.theme") as typeof theme) || "system"; } catch { /* ignore */ }
  applyTheme(theme);
  try { setLang(localStorage.getItem("pipestory.lang") || resolve("auto")); } catch { setLang(resolve("auto")); }
}

export default mount(quick ? QuickNote : App, { target: document.getElementById("app")! });
