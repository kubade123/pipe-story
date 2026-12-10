// The in-page stand-in for Android's toast (the browser preview and tests); the app uses the real one.
export const toasts = $state({ text: "" });
let timer: ReturnType<typeof setTimeout> | undefined;

export function flash(text: string, ms = 2800) {
  toasts.text = text;
  clearTimeout(timer);
  timer = setTimeout(() => (toasts.text = ""), ms);
}
