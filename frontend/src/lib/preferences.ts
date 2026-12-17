// Student display and editor preferences. The server is the source of truth; a localStorage
// copy lets the page paint with the right theme before the first API response arrives.

export type Settings = {
  theme: "light" | "dark" | "system";
  text_size: "small" | "medium" | "large";
  high_contrast: boolean;
  reduced_motion: boolean;
  notify_reviews: boolean;
  notify_assessments: boolean;
  notify_announcements: boolean;
  weekly_digest: boolean;
  editor_font_size: number;
  tab_size: 2 | 4 | 8;
  word_wrap: boolean;
  default_language: "python" | "c" | "cpp" | "java" | "javascript";
  weekly_task_goal: number;
};

export const DEFAULT_SETTINGS: Settings = {
  theme: "light",
  text_size: "medium",
  high_contrast: false,
  reduced_motion: false,
  notify_reviews: true,
  notify_assessments: true,
  notify_announcements: true,
  weekly_digest: true,
  editor_font_size: 14,
  tab_size: 4,
  word_wrap: false,
  default_language: "python",
  weekly_task_goal: 5,
};

const STORAGE_KEY = "elite.settings";
const TEXT_PX = { small: 14, medium: 16, large: 18 } as const;

export function cachedSettings(): Settings {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (raw) return { ...DEFAULT_SETTINGS, ...JSON.parse(raw) };
  } catch {
    // Storage blocked or corrupt: fall back to defaults.
  }
  return DEFAULT_SETTINGS;
}

export function applySettings(settings: Settings) {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(settings));
  } catch {
    // Not persisting is fine; the server copy still applies on next load.
  }
  const root = document.documentElement;
  const dark =
    settings.theme === "dark" ||
    (settings.theme === "system" && window.matchMedia("(prefers-color-scheme: dark)").matches);
  root.classList.toggle("theme-dark", dark);
  root.classList.toggle("high-contrast", settings.high_contrast);
  root.classList.toggle("reduce-motion", settings.reduced_motion);
  root.style.fontSize = `${TEXT_PX[settings.text_size]}px`;
}

/** Clears student-only display tweaks so staff and signed-out pages render normally. */
export function resetDisplay() {
  const root = document.documentElement;
  root.classList.remove("theme-dark", "high-contrast", "reduce-motion");
  root.style.fontSize = "";
}
