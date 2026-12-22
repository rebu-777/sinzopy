import "@/App.css";
import { BrowserRouter, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { Toaster } from "@/components/ui/sonner";
import { AuthProvider, useAuth } from "@/context/AuthContext";
import { AdminLayout } from "@/components/AdminLayout";
import { UserLayout } from "@/components/UserLayout";
import Login from "@/pages/Login";
import Landing from "@/pages/Landing";
import Signup from "@/pages/Signup";
import Games from "@/pages/Games";
import Play from "@/pages/Play";
import DemoIds from "@/pages/admin/DemoIds";
import FeaturedGames from "@/pages/admin/FeaturedGames";
import GamesDashboard from "@/pages/admin/games/GamesDashboard";
import GameCatalog from "@/pages/admin/games/GameCatalog";
import Categories from "@/pages/admin/games/Categories";
import Providers from "@/pages/admin/games/Providers";
import GameApiSettings from "@/pages/admin/GameApiSettings";
import { homeFor } from "@/lib/home";
import Withdraw from "@/pages/user/Withdraw";
import Withdrawals from "@/pages/admin/Withdrawals";
import Account from "@/pages/Account";
import UserHome from "@/pages/user/UserHome";
import UserHistory from "@/pages/user/UserHistory";
import PaymentResult from "@/pages/user/PaymentResult";
import Dashboard from "@/pages/admin/Dashboard";
import PayIns from "@/pages/admin/PayIns";
import Payouts from "@/pages/admin/Payouts";
import AllTransactions from "@/pages/admin/AllTransactions";
import Gateways from "@/pages/admin/Gateways";
import Users from "@/pages/admin/Users";
import Reports from "@/pages/admin/Reports";
import AuditLogs from "@/pages/admin/AuditLogs";
import SettingsPage from "@/pages/admin/Settings";
import BotPage from "@/pages/admin/Bot";

function Guard({ role, children }) {
  const { user, loading } = useAuth();
  const loc = useLocation();
  if (loading) return <div className="min-h-screen grid place-items-center text-sm text-slate-500">Loading…</div>;
  if (!user) return <Navigate to="/login" replace state={{ from: loc.pathname }} />;
  if (role && user.role !== role) return <Navigate to={homeFor(user.role)} replace />;
  const accountPath = user.role === "admin" ? "/admin/account" : "/app/account";
  if (user.must_change_password && loc.pathname !== accountPath) return <Navigate to={accountPath} replace />;
  return children;
}

function Home() {
  const { user, loading } = useAuth();
  if (loading) return null;
  if (!user) return <Landing />;
  return <Navigate to={homeFor(user.role)} replace />;
}

export default function App() {
  return (
    <AuthProvider>
      <BrowserRouter>
        <Routes>
          <Route path="/" element={<Home />} />
          <Route path="/login" element={<Login />} />
          <Route path="/signup" element={<Signup />} />
          <Route path="/games" element={<Games />} />
          <Route path="/play" element={<Guard role="demo"><Play /></Guard>} />
          <Route element={<Guard role="user"><UserLayout /></Guard>}>
            <Route path="/app" element={<UserHome />} />
            <Route path="/app/withdraw" element={<Withdraw />} />
            <Route path="/app/history" element={<UserHistory />} />
            <Route path="/app/account" element={<Account />} />
            <Route path="/payment/result" element={<PaymentResult />} />
          </Route>
          <Route element={<Guard role="admin"><AdminLayout /></Guard>}>
            <Route path="/admin" element={<Dashboard />} />
            <Route path="/admin/payins" element={<PayIns />} />
            <Route path="/admin/payouts" element={<Payouts />} />
            <Route path="/admin/withdrawals" element={<Withdrawals />} />
            <Route path="/admin/transactions" element={<AllTransactions />} />
            <Route path="/admin/gateways" element={<Gateways />} />
            <Route path="/admin/users" element={<Users />} />
            <Route path="/admin/reports" element={<Reports />} />
            <Route path="/admin/audit" element={<AuditLogs />} />
            <Route path="/admin/settings" element={<SettingsPage />} />
            <Route path="/admin/bot" element={<BotPage />} />
            <Route path="/admin/demo-ids" element={<DemoIds />} />
            <Route path="/admin/featured-games" element={<FeaturedGames />} />
            <Route path="/admin/games" element={<GamesDashboard />} />
            <Route path="/admin/games/catalog" element={<GameCatalog />} />
            <Route path="/admin/games/categories" element={<Categories />} />
            <Route path="/admin/games/providers" element={<Providers />} />
            <Route path="/admin/games/api" element={<GameApiSettings />} />
            <Route path="/admin/account" element={<Account />} />
          </Route>
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </BrowserRouter>
      <Toaster richColors position="top-right" />
    </AuthProvider>
  );
}
