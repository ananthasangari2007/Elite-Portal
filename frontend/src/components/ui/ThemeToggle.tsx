import { Moon, Sun } from "lucide-react";
import { useTheme } from "../../lib/theme";

export function ThemeToggle() {
  const { isDark, toggleTheme } = useTheme();

  return (
    <button
      type="button"
      onClick={toggleTheme}
      role="switch"
      aria-checked={isDark}
      aria-label={isDark ? "Switch to light mode" : "Switch to dark mode"}
      title={isDark ? "Switch to light mode" : "Switch to dark mode"}
      className={`relative inline-flex h-8 w-14 shrink-0 items-center rounded-full border p-1 transition-colors duration-200 focus:outline-none focus:ring-2 focus:ring-[#16284C]/30 ${
        isDark
          ? "border-slate-700 bg-slate-800 shadow-inner"
          : "border-[#E9D79E] bg-gradient-to-r from-[#F9E7A8] to-[#F5F0DF]"
      }`}
    >
      <span
        className={`flex h-6 w-6 items-center justify-center rounded-full shadow-sm transition-transform duration-200 ${
          isDark
            ? "translate-x-6 bg-slate-950 text-sky-300"
            : "translate-x-0 bg-gradient-to-br from-[#FCD34D] to-[#F59E0B] text-white"
        }`}
      >
        {isDark ? <Moon className="h-3.5 w-3.5" /> : <Sun className="h-3.5 w-3.5" />}
      </span>
    </button>
  );
}
