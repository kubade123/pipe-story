// Light, dark or the system's choice; kept in this webview (a per-PC preference).
// Changed from the avatar menu and Settings > App.
export type Theme = "system" | "light" | "dark";

export const theme = $state({ value: "system" as Theme });

export function applyTheme(x: Theme): void {
  theme.value = x;
  if (typeof document !== "undefined") {
    if (x === "system") delete document.documentElement.dataset.theme;
    else document.documentElement.dataset.theme = x;
  }
  try {
    localStorage.setItem("pipestory.theme", x);
  } catch {
    /* storage may be unavailable */
  }
}
