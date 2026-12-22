import { Moon, Sun } from "lucide-react";
import { THEME_COOKIE } from "../lib/theme";

function switchTheme() {
  const dark = document.documentElement.classList.toggle("dark");
  const secure = window.location.protocol === "https:" ? "; Secure" : "";
  document.cookie = `${THEME_COOKIE}=${dark ? "dark" : "light"}; Path=/; Max-Age=31536000; SameSite=Lax${secure}`;
}

export function ThemeToggle({ className = "" }: { className?: string }) {
  return (
    <button
      type="button"
      title="Switch between light and dark"
      onClick={switchTheme}
      className={"grid size-10 place-items-center rounded-full border border-line bg-surface text-soft shadow-sm transition hover:text-ink " + className}
    >
      {/* As in Nucleus: the icon shows the current theme, the name says what it switches to. */}
      <Sun size={16} className="dark:hidden" aria-hidden="true" />
      <Moon size={16} className="hidden dark:block" aria-hidden="true" />
      <span className="sr-only dark:hidden">Dark mode</span>
      <span className="hidden dark:sr-only dark:inline">Light mode</span>
    </button>
  );
}
