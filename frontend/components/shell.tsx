import {
  CalendarDays,
  ClipboardList,
  FileText,
  LayoutDashboard,
  LogOut,
  Menu,
  Settings,
  Users,
  Wallet,
  X,
  ChevronDown,
  UserRound,
} from "lucide-react";
import { ThemeToggle } from "./theme-toggle";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { Button } from "./ui";

export const navigation = [
  { id: "dashboard", label: "Dashboard", icon: LayoutDashboard },
  { id: "runs", label: "Payslips", icon: CalendarDays },
  { id: "employees", label: "Employees", icon: Users },
  { id: "tax", label: "Annual tax", icon: FileText },
  { id: "audit", label: "Audit history", icon: ClipboardList },
  { id: "settings", label: "Settings", icon: Settings },
] as const;
export type Section = (typeof navigation)[number]["id"];

export function Shell({
  section,
  navigate,
  logout,
  children,
  displayName,
}: {
  section: Section;
  navigate: (value: Section) => void;
  logout: () => void;
  children: ReactNode;
  displayName: string | null;
}) {
  const [mobile, setMobile] = useState(false);
  const [account, setAccount] = useState(false);
  const accountRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const close = (event: PointerEvent) => {
      if (!accountRef.current?.contains(event.target as Node))
        setAccount(false);
    };
    const escape = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setAccount(false);
        setMobile(false);
      }
    };
    document.addEventListener("pointerdown", close);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("pointerdown", close);
      document.removeEventListener("keydown", escape);
    };
  }, []);
  const initials = displayName
    ?.trim()
    .split(/\s+/)
    .slice(0, 2)
    .map((value) => value[0]?.toUpperCase())
    .join("");
  function nav(value: Section) {
    if (section !== value) navigate(value);
    setMobile(false);
  }
  const group = (heading: string, items: (typeof navigation)[number][]) => (
    <div>
      <p className="px-3 pb-2 text-[11px] font-semibold uppercase tracking-wider text-sidebar-muted">
        {heading}
      </p>
      <div className="space-y-1">
        {items.map(({ id, label, icon: Icon }) => (
          <button
            key={id}
            aria-current={section === id ? "page" : undefined}
            onClick={() => nav(id)}
            className={
              "flex min-h-10 w-full items-center gap-3 rounded-xl px-3 py-2.5 text-left text-sm font-semibold transition-colors " +
              (section === id
                ? "bg-sidebar-active text-brand-strong"
                : "text-soft hover:bg-sidebar-hover hover:text-ink")
            }
          >
            <Icon
              size={18}
              strokeWidth={1.7}
              className={
                section === id ? "text-brand-strong" : "text-soft"
              }
            />
            <span>{label}</span>
          </button>
        ))}
      </div>
    </div>
  );
  const sidebar = (
    <>
      <div className="flex items-center gap-3 px-5 py-5">
        <span className="grid size-10 place-items-center rounded-xl bg-linear-to-tr from-[#1d4ed8] via-[#3b82f6] to-[#2dd4bf] text-white">
          <Wallet size={22} strokeWidth={1.7} />
        </span>
        <div>
          <div className="text-base font-bold tracking-tight text-ink">
            Bespoke
          </div>
          <div className="text-xs text-muted">Payroll</div>
        </div>
      </div>
      <nav
        aria-label="Main navigation"
        className="flex flex-col gap-7 px-3 pt-4"
      >
        {group("Workspace", navigation.slice(0, 4))}
        {group("Administration", navigation.slice(4))}
      </nav>
      <div className="mt-auto border-t border-sidebar-line p-3">
        <button
          onClick={logout}
          className="flex w-full items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-semibold text-soft hover:bg-sidebar-hover hover:text-ink"
        >
          <LogOut size={17} />
          Sign out
        </button>
      </div>
    </>
  );
  return (
    <div className="min-h-screen">
      <aside className="fixed inset-y-0 left-0 hidden w-56 flex-col border-r border-sidebar-line bg-sidebar lg:flex">
        {sidebar}
      </aside>
      {mobile && (
        <div className="fixed inset-0 z-40 bg-black/55 lg:hidden">
          <aside className="flex h-full w-64 flex-col bg-sidebar">
            <button
              aria-label="Close menu"
              onClick={() => setMobile(false)}
              className="ml-auto p-3 text-ink"
            >
              <X size={20} />
            </button>
            {sidebar}
          </aside>
        </div>
      )}
      <div className="lg:pl-56">
        <header className="sticky top-0 z-20 flex h-16 items-center justify-between bg-topbar px-5 backdrop-blur-xl sm:px-8">
          <div className="flex items-center gap-3">
            <button
              className="text-ink lg:hidden"
              aria-label="Open menu"
              onClick={() => setMobile(true)}
            >
              <Menu size={24} />
            </button>
            <span className="hidden text-sm text-muted sm:inline">Payroll</span>
            <span className="hidden text-line sm:inline">/</span>
            <span className="text-sm font-semibold">
              {navigation.find((n) => n.id === section)?.label}
            </span>
          </div>
          <div className="flex items-center gap-3">
          <ThemeToggle />
          <div ref={accountRef} className="relative">
            <button
              aria-expanded={account}
              aria-label="Account menu"
              onClick={() => setAccount(!account)}
              className="flex items-center gap-2.5 rounded-lg px-2 py-1.5 hover:bg-hover"
            >
              <span className="grid size-9 place-items-center rounded-full bg-avatar text-xs font-semibold text-white">
                {initials || <UserRound size={18} />}
              </span>
              <span className="hidden max-w-44 truncate text-sm font-medium sm:inline">
                {displayName ?? "Account"}
              </span>
              <ChevronDown size={15} className="text-muted" />
            </button>
            {account && (
              <div className="absolute top-full right-0 mt-2 w-52 rounded-lg border border-line bg-surface p-2 shadow-lg">
                <p className="px-3 py-2 text-xs text-muted">
                  Payroll staff session
                </p>
                <Button
                  variant="ghost"
                  className="w-full justify-start"
                  onClick={logout}
                >
                  <LogOut size={16} /> Sign out
                </Button>
              </div>
            )}
          </div>
          </div>
        </header>
        <main className={`mx-auto px-5 py-7 sm:px-8 lg:py-9 ${section === "runs" || section === "tax" ? "max-w-[1800px]" : "max-w-7xl"}`}>
          {children}
        </main>
      </div>
    </div>
  );
}
