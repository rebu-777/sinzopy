import { NavLink, Outlet, useNavigate } from "react-router-dom";
import { Banknote, History, LogOut, UserRound, Wallet2 } from "lucide-react";
import { useAuth } from "@/context/AuthContext";
import { MoonMark } from "@/components/MoonMark";

const ALL_LINKS = [
  { to: "/app", label: "Deposit", icon: Wallet2, end: true },
  { to: "/app/withdraw", label: "Withdraw", icon: Banknote, selfOnly: true },
  { to: "/app/history", label: "History", icon: History },
  { to: "/app/account", label: "Account", icon: UserRound },
];

export const UserLayout = () => {
  const { user, logout } = useAuth();
  const nav = useNavigate();
  const LINKS = ALL_LINKS.filter((l) => !l.selfOnly || (user?.signup_source === "self" && user?.approval === "APPROVED"));
  return (
    <div className="min-h-screen bg-[#f8fafc] pb-20 sm:pb-0">
      <header className="sticky top-0 z-20 bg-white/85 backdrop-blur-md border-b border-slate-200">
        <div className="max-w-5xl mx-auto px-4 sm:px-6 h-16 flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <div className="h-8 w-8 rounded-md bg-[#7C3AED] grid place-items-center text-white">
              <MoonMark className="h-5 w-5" />
            </div>
            <span className="font-bold tracking-tight">Moongames</span>
          </div>
          <nav className="hidden sm:flex items-center gap-1">
            {LINKS.map((l) => (
              <NavLink key={l.to} to={l.to} end={l.end} data-testid={`user-nav-${l.label.toLowerCase()}`}
                className={({ isActive }) => `px-3.5 py-2 rounded-md text-sm font-medium transition-colors ${isActive ? "bg-[#efe9fd] text-[#4c1d95]" : "text-slate-600 hover:bg-slate-100"}`}>
                {l.label}
              </NavLink>
            ))}
          </nav>
          <div className="flex items-center gap-3">
            <span className="hidden md:block text-sm text-slate-600" data-testid="user-greeting">{user?.full_name}</span>
            <button data-testid="logout-button" onClick={async () => { await logout(); nav("/login"); }} className="p-2 rounded-md text-slate-500 hover:bg-slate-100 hover:text-red-700" title="Log out">
              <LogOut className="h-4 w-4" />
            </button>
          </div>
        </div>
      </header>
      <main className="max-w-5xl mx-auto px-4 sm:px-6 py-8 sm:py-12">
        {user?.approval === "PENDING_APPROVAL" && (
          <div className="mb-8 rounded-xl border border-amber-200 bg-amber-50 px-5 py-4 text-sm text-amber-900" data-testid="approval-pending-banner">
            <div className="font-semibold">Account pending approval</div>
            <div className="mt-0.5">Your account has been created successfully. Please wait for administrator approval before accessing deposit and withdrawal services.</div>
          </div>
        )}
        <Outlet />
      </main>
      <nav className="sm:hidden fixed bottom-0 inset-x-0 z-20 bg-white border-t border-slate-200 grid" style={{ gridTemplateColumns: `repeat(${LINKS.length}, minmax(0, 1fr))` }}>
        {LINKS.map((l) => (
          <NavLink key={l.to} to={l.to} end={l.end} data-testid={`user-mobile-nav-${l.label.toLowerCase()}`}
            className={({ isActive }) => `flex flex-col items-center gap-0.5 py-2.5 text-[11px] font-medium ${isActive ? "text-[#7C3AED]" : "text-slate-500"}`}>
            <l.icon className="h-5 w-5" strokeWidth={1.8} />{l.label}
          </NavLink>
        ))}
      </nav>
    </div>
  );
};
