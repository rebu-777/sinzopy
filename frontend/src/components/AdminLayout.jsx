import { useState } from "react";
import { NavLink, Outlet, useNavigate } from "react-router-dom";
import { ArrowDownLeft, ArrowUpRight, Bot, Building2, HandCoins, BarChart3, FileClock, Flame, Gamepad2, LayoutDashboard, Library, ListTree, LogOut, Menu, Network, Plug, Settings, ShieldCheck, Tags, UserCog, UserRoundCheck, Users, X } from "lucide-react";
import { useAuth } from "@/context/AuthContext";
import { MoonMark } from "@/components/MoonMark";

const NAV = [
  { group: "Overview", items: [{ to: "/admin", label: "Dashboard", icon: LayoutDashboard, end: true }] },
  { group: "Operations", items: [
    { to: "/admin/payins", label: "Pay-In Transactions", icon: ArrowDownLeft },
    { to: "/admin/payouts", label: "Payout Management", icon: ArrowUpRight },
    { to: "/admin/withdrawals", label: "Withdrawal Requests", icon: HandCoins },
    { to: "/admin/transactions", label: "All Transactions", icon: ListTree },
    { to: "/admin/reports", label: "Reports", icon: BarChart3 },
  ] },
  { group: "Routing & Gateways", items: [{ to: "/admin/gateways", label: "Gateway Management", icon: Network }] },
  { group: "Games", items: [
    { to: "/admin/games", label: "Games Dashboard", icon: Gamepad2, end: true },
    { to: "/admin/games/catalog", label: "Game Catalog", icon: Library },
    { to: "/admin/games/categories", label: "Categories", icon: Tags },
    { to: "/admin/games/providers", label: "Providers & Studios", icon: Building2 },
    { to: "/admin/featured-games", label: "Featured Games", icon: Flame },
    { to: "/admin/demo-ids", label: "Demo-ID Accounts", icon: UserRoundCheck },
    { to: "/admin/games/api", label: "Game API Settings", icon: Plug },
  ] },
  { group: "Administration", items: [
    { to: "/admin/users", label: "User Management", icon: Users },
    { to: "/admin/audit", label: "Audit Logs", icon: FileClock },
    { to: "/admin/bot", label: "Telegram Bot", icon: Bot },
    { to: "/admin/settings", label: "System Settings", icon: Settings },
    { to: "/admin/account", label: "My Account & MFA", icon: UserCog },
  ] },
];

const Brand = () => (
  <div className="flex items-center gap-2.5 px-5 h-16 border-b border-slate-200">
    <div className="h-8 w-8 rounded-md bg-[#7C3AED] grid place-items-center text-white">
      <MoonMark className="h-5 w-5" />
    </div>
    <div>
      <div className="font-bold text-[15px] leading-tight tracking-tight">Moongames</div>
      <div className="text-[10px] uppercase tracking-[0.18em] text-slate-500">Admin Console</div>
    </div>
  </div>
);

const SideNav = ({ onNav }) => (
  <nav className="flex-1 overflow-y-auto px-3 py-4 space-y-6">
    {NAV.map((g) => (
      <div key={g.group}>
        <div className="px-3 mb-1.5 text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-400">{g.group}</div>
        <div className="space-y-0.5">
          {g.items.map((it) => (
            <NavLink key={it.to} to={it.to} end={it.end} onClick={onNav}
              data-testid={`nav-${it.to.replace(/\//g, "-").slice(1)}`}
              className={({ isActive }) => `flex items-center gap-3 rounded-md px-3 py-2 text-[13.5px] font-medium transition-colors duration-150 ${isActive ? "bg-[#efe9fd] text-[#4c1d95]" : "text-slate-600 hover:bg-slate-100 hover:text-slate-900"}`}>
              <it.icon className="h-4 w-4" strokeWidth={1.8} />
              {it.label}
            </NavLink>
          ))}
        </div>
      </div>
    ))}
  </nav>
);

export const AdminLayout = () => {
  const { user, logout } = useAuth();
  const nav = useNavigate();
  const [open, setOpen] = useState(false);
  const doLogout = async () => { await logout(); nav("/login"); };
  return (
    <div className="min-h-screen flex bg-[#f8fafc]">
      <aside className={`fixed inset-y-0 left-0 z-40 w-60 bg-white border-r border-slate-200 flex flex-col transition-transform duration-200 lg:translate-x-0 ${open ? "translate-x-0" : "-translate-x-full"}`}>
        <Brand />
        <SideNav onNav={() => setOpen(false)} />
        <div className="border-t border-slate-200 p-3">
          <div className="flex items-center gap-2.5 px-2 py-2">
            <div className="h-8 w-8 rounded-full bg-slate-900 text-white grid place-items-center text-xs font-semibold">{user?.username?.[0]?.toUpperCase()}</div>
            <div className="min-w-0 flex-1">
              <div className="text-sm font-semibold truncate" data-testid="admin-username">{user?.username}</div>
              <div className="flex items-center gap-1 text-[11px] text-slate-500"><ShieldCheck className="h-3 w-3" />{user?.mfa_enabled ? "MFA on" : "MFA off"}</div>
            </div>
            <button data-testid="logout-button" onClick={doLogout} className="p-2 rounded-md text-slate-500 hover:bg-slate-100 hover:text-red-700" title="Log out"><LogOut className="h-4 w-4" /></button>
          </div>
        </div>
      </aside>
      {open && <div className="fixed inset-0 z-30 bg-slate-900/30 lg:hidden" onClick={() => setOpen(false)} />}
      <div className="flex-1 lg:pl-60 min-w-0">
        <header className="lg:hidden sticky top-0 z-20 h-14 bg-white border-b border-slate-200 flex items-center px-4 gap-3">
          <button data-testid="mobile-nav-toggle" onClick={() => setOpen(!open)} className="p-1.5 rounded-md hover:bg-slate-100">{open ? <X className="h-5 w-5" /> : <Menu className="h-5 w-5" />}</button>
          <span className="font-bold">Moongames Admin</span>
        </header>
        <main className="px-4 sm:px-8 py-6 sm:py-8 max-w-[1360px] mx-auto"><Outlet /></main>
      </div>
    </div>
  );
};

export const PageHeader = ({ title, subtitle, children }) => (
  <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-4 mb-6 rise">
    <div>
      <h1 className="text-2xl font-semibold tracking-tight text-slate-900" data-testid="page-title">{title}</h1>
      {subtitle && <p className="text-sm text-slate-500 mt-1">{subtitle}</p>}
    </div>
    {children && <div className="flex flex-wrap items-center gap-2">{children}</div>}
  </div>
);
