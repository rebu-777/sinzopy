import { Link } from "react-router-dom";

export const AuthShell = ({ children }) => (
  <div className="min-h-screen w-full flex items-center justify-center bg-[#f1f5f9] px-4 py-10" data-testid="auth-shell">
    <div className="w-full max-w-md rise">
      <Link to="/" className="flex items-center justify-center gap-2.5 mb-6" data-testid="auth-brand">
        <div className="h-9 w-9 rounded-md bg-[#0353a4] grid place-items-center text-white font-bold">S</div>
        <span className="text-lg font-bold tracking-tight">Sinzopy</span>
      </Link>
      <div className="bg-white border border-slate-200 rounded-2xl shadow-sm p-6 sm:p-9">{children}</div>
    </div>
  </div>
);
