<script lang="ts" module>
  // Outline icons of the 0.9 shell (drawn for PipeStory; 24 px grid, stroke only).
  export const ICONS: Record<string, string> = {
    menu: "M4 7h16M4 12h16M4 17h16",
    search: "M11 4.5a6.5 6.5 0 1 1 0 13 6.5 6.5 0 0 1 0-13zM16 16l4.5 4.5",
    mic: "M12 3a3 3 0 0 1 3 3v5a3 3 0 0 1-6 0V6a3 3 0 0 1 3-3zM5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21",
    bell: "M6 16v-5a6 6 0 0 1 12 0v5l1.5 2h-15zM10 20.5a2 2 0 0 0 4 0",
    home: "M4 11l8-6.5 8 6.5V20h-5v-5.5H9V20H4z",
    library: "M7 4h10v16l-5-3.5L7 20z",
    back: "M3.8 12a8.2 8.2 0 1 0 2.5-5.9M3 4.5v4h4M12 7.5V12l3 2",
    stats: "M4 20h16M7 17v-5M12 17V6M17 17v-8",
    note: "M14 4H6v16h12V8zM14 4v4h4M9 13h6M9 16.5h4",
    phone: "M9.5 3h5A2.5 2.5 0 0 1 17 5.5v13a2.5 2.5 0 0 1-2.5 2.5h-5A2.5 2.5 0 0 1 7 18.5v-13A2.5 2.5 0 0 1 9.5 3zM11 17.5h2",
    star: "M12 3.8l2.5 5.3 5.7.5-4.3 3.8 1.3 5.6-5.2-3-5.2 3 1.3-5.6-4.3-3.8 5.7-.5z",
    bookmark: "M7 4h10v16l-5-3.5L7 20zM12 8v5M9.5 10.5h5",
    play: "M8.5 5.5v13l10-6.5z",
    music: "M9 18V5.5l10-2V16M9 18a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0zM19 16a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0zM9 9.5l10-2",
    share: "M12 15V4M8 8l4-4 4 4M5 13v6.5h14V13",
    chev: "M9 6l6 6-6 6",
    down: "M6 9l6 6 6-6",
    x: "M6 6l12 12M18 6L6 18",
    left: "M19 12H5M11 6l-6 6 6 6",
    comment: "M5 5h14v10h-9l-4 4v-4H5z",
    settings: "M4 7h9M18 7h2M4 17h4M13 17h7M15.5 4.7a2.3 2.3 0 1 1 0 4.6 2.3 2.3 0 0 1 0-4.6zM10.5 14.7a2.3 2.3 0 1 1 0 4.6 2.3 2.3 0 0 1 0-4.6z",
    sync: "M4.5 12a7.5 7.5 0 0 1 13.2-4.9M19.5 12a7.5 7.5 0 0 1-13.2 4.9M18 3.5v4h-4M6 20.5v-4h4",
    clock: "M12 3.5a8.5 8.5 0 1 1 0 17 8.5 8.5 0 0 1 0-17zM12 7.5V12l3 2",
    check: "M5 12.5l4.5 4.5L19 7.5",
    heart: "M12 20s-7-4.4-7-10a4 4 0 0 1 7-2.6A4 4 0 0 1 19 10c0 5.6-7 10-7 10z",
    help: "M12 3.5a8.5 8.5 0 1 1 0 17 8.5 8.5 0 0 1 0-17zM9.6 9.6a2.5 2.5 0 1 1 3.4 2.3c-.6.3-1 .8-1 1.6M12 16.6v.3",
    doc: "M7 3.5h7l4 4v13H7zM14 3.5v4h4M9.5 12.5h6M9.5 16h4",
    ext: "M14 5h5v5M19 5l-8 8M17 13.5V19H5V7h5.5",
    alert: "M12 3.5a8.5 8.5 0 1 1 0 17 8.5 8.5 0 0 1 0-17zM12 7.5v5.5M12 16.3v.2",
    user: "M12 5a3.5 3.5 0 1 1 0 7 3.5 3.5 0 0 1 0-7zM5 20c1-3.5 3.8-5.5 7-5.5s6 2 7 5.5",
    sun: "M12 8a4 4 0 1 1 0 8 4 4 0 0 1 0-8zM12 2.5v2M12 19.5v2M4.6 4.6l1.4 1.4M18 18l1.4 1.4M2.5 12h2M19.5 12h2M4.6 19.4L6 18M18 6l1.4-1.4",
    health: "M3.5 12h4l2-5 4 10 2-5h5",
    pause: "M9 5.5v13M15 5.5v13",
    plus: "M12 5v14M5 12h14",
    minus: "M5 12h14",
    command: "M9 9h6v6H9zM9 9V7a2 2 0 1 0-2 2zM15 9V7a2 2 0 1 1 2 2zM9 15v2a2 2 0 1 1-2-2zM15 15v2a2 2 0 1 0 2-2z",
  };
</script>

<script lang="ts">
  let { name, size = "", label = "" }: { name: keyof typeof ICONS | string; size?: "" | "sm" | "xs"; label?: string } = $props();
</script>

<svg class="i {size}" viewBox="0 0 24 24" aria-hidden={label ? undefined : "true"} role={label ? "img" : undefined} aria-label={label || undefined}><path d={ICONS[name] ?? ""} /></svg>
