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
} from "lucide-react";
import { useState, type ReactNode } from "react";
import { Button } from "./ui";
export const navigation = [
  { id: "dashboard", label: "Dashboard", icon: LayoutDashboard },
  { id: "employees", label: "Employees", icon: Users },
  { id: "runs", label: "Payroll runs", icon: CalendarDays },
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
}: {
  section: Section;
  navigate: (value: Section) => void;
  logout: () => void;
  children: ReactNode;
}) {
  const [open, setOpen] = useState(false);
  function nav(value: Section) {
    navigate(value);
    setOpen(false);
  }
  const sidebar = (
    <>
      <div className="flex items-center gap-3 px-5 py-7">
        <div className="rounded-xl bg-brand p-2.5 text-white">
          <Wallet size={22} />
        </div>
        <div>
          <div className="font-bold tracking-tight">Bespoke</div>
          <div className="text-xs text-muted">Payroll</div>
        </div>
      </div>
      <nav className="space-y-1 px-3">
        {navigation.map(({ id, label, icon: Icon }) => (
          <button
            key={id}
            onClick={() => nav(id)}
            aria-current={section === id ? "page" : undefined}
            className={
              "flex w-full items-center gap-3 rounded-lg px-3 py-3 text-left text-sm font-medium " +
              (section === id
                ? "bg-brand-soft text-brand"
                : "text-muted hover:bg-canvas hover:text-ink")
            }
          >
            <Icon size={19} />
            {label}
          </button>
        ))}
      </nav>
      <div className="mt-auto border-t border-line p-4">
        <Button
          variant="ghost"
          className="w-full justify-start"
          onClick={logout}
        >
          <LogOut size={18} />
          Sign out
        </Button>
      </div>
    </>
  );
  return (
    <div className="min-h-screen">
      <aside className="fixed inset-y-0 left-0 hidden w-60 flex-col border-r border-line bg-surface lg:flex">
        {sidebar}
      </aside>
      {open && (
        <div className="fixed inset-0 z-40 bg-ink/30 lg:hidden">
          <aside className="flex h-full w-64 flex-col bg-surface">
            <div className="flex justify-end px-2 pt-2">
              <Button
                variant="ghost"
                onClick={() => setOpen(false)}
                aria-label="Close menu"
              >
                <X size={20} />
              </Button>
            </div>
            {sidebar}
          </aside>
        </div>
      )}
      <div className="lg:pl-60">
        <header className="sticky top-0 z-20 flex h-16 items-center justify-between border-b border-line bg-surface px-5 sm:px-8">
          <div className="flex items-center gap-3">
            <button
              className="text-ink lg:hidden"
              aria-label="Open menu"
              onClick={() => setOpen(true)}
            >
              <Menu size={24} />
            </button>
            <span className="text-sm font-medium text-muted">
              {navigation.find((n) => n.id === section)?.label}
            </span>
          </div>
          <div className="flex items-center gap-2 text-sm font-medium">
            <span className="grid size-8 place-items-center rounded-full bg-brand-soft text-brand">
              PA
            </span>
            <span className="hidden sm:inline">Payroll Admin</span>
          </div>
        </header>
        <main className="mx-auto max-w-7xl p-5 sm:p-9">{children}</main>
      </div>
    </div>
  );
}
