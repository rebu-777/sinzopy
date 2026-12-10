import { useState } from "react";
import { Link, Navigate, useNavigate } from "react-router-dom";
import { Lock, User } from "lucide-react";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { api, errMsg } from "@/lib/api";
import { useAuth } from "@/context/AuthContext";
import { HumanCheck } from "@/components/HumanCheck";
import { AuthShell } from "@/components/AuthShell";
import { homeFor } from "@/lib/home";

export default function Login() {
  const { user, setUser } = useAuth();
  const nav = useNavigate();
  const [form, setForm] = useState({ username: "", password: "", mfa_code: "" });
  const [mfa, setMfa] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [forgot, setForgot] = useState(false);
  const [human, setHuman] = useState(() => sessionStorage.getItem("human_ok") === "1");

  if (user) return <Navigate to={homeFor(user.role)} replace />;
  if (!human) return <HumanCheck onPass={() => setHuman(true)} />;

  const submit = async (e) => {
    e.preventDefault();
    setError("");
    setBusy(true);
    try {
      const { data } = await api.post("/auth/login", { username: form.username, password: form.password, mfa_code: mfa ? form.mfa_code : undefined });
      if (data.mfa_required) { setMfa(true); return; }
      setUser(data.user);
      nav(homeFor(data.user.role), { replace: true });
    } catch (err) { setError(errMsg(err)); } finally { setBusy(false); }
  };

  return (
    <AuthShell>
      <form onSubmit={submit} data-testid="login-form">
        <h2 className="text-2xl font-semibold tracking-tight">Sign in</h2>
        <p className="text-sm text-slate-500 mt-1 mb-7">Welcome back. Enter your details to continue.</p>
        {!mfa ? (
          <div className="space-y-4">
            <div className="space-y-1.5">
              <Label htmlFor="username">Username or email</Label>
              <div className="relative">
                <User className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-slate-400" />
                <Input id="username" autoComplete="username" data-testid="login-username-input" className="pl-9 h-11 bg-white"
                  value={form.username} onChange={(e) => setForm({ ...form, username: e.target.value })} required />
              </div>
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="password">Password</Label>
              <div className="relative">
                <Lock className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-slate-400" />
                <Input id="password" type="password" autoComplete="current-password" data-testid="login-password-input" className="pl-9 h-11 bg-white"
                  value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} required />
              </div>
            </div>
          </div>
        ) : (
          <div className="space-y-1.5">
            <Label htmlFor="mfa">Authenticator code</Label>
            <Input id="mfa" inputMode="numeric" autoFocus maxLength={6} data-testid="login-mfa-input" className="h-11 bg-white tracking-[0.4em] text-center text-lg font-mono"
              value={form.mfa_code} onChange={(e) => setForm({ ...form, mfa_code: e.target.value.replace(/\D/g, "") })} required />
            <p className="text-xs text-slate-500">Enter the 6-digit code from your authenticator app.</p>
          </div>
        )}
        {error && <div className="mt-4 rounded-md bg-red-50 border border-red-200 px-3 py-2 text-sm text-red-800" data-testid="login-error">{error}</div>}
        <Button type="submit" disabled={busy} data-testid="login-submit-button" className="w-full h-11 mt-6 bg-[#0353a4] hover:bg-[#02366d] font-semibold">
          {busy ? "Signing in…" : mfa ? "Verify & sign in" : "Sign in"}
        </Button>
        <div className="mt-4 flex justify-between text-sm">
          {mfa ? <button type="button" className="text-slate-500 hover:text-slate-800" onClick={() => setMfa(false)}>Back</button> : <span />}
          <button type="button" className="text-[#0353a4] hover:underline" onClick={() => setForgot(true)} data-testid="forgot-password-link">Forgot password?</button>
        </div>
        <p className="mt-6 pt-5 border-t border-slate-100 text-sm text-slate-600 text-center">
          New here? <Link to="/signup" className="text-[#0353a4] font-semibold hover:underline" data-testid="login-signup-link">Create an account</Link>
        </p>
      </form>
      <Dialog open={forgot} onOpenChange={setForgot}>
        <DialogContent data-testid="forgot-password-dialog">
          <DialogHeader>
            <DialogTitle>Reset your password</DialogTitle>
            <DialogDescription>
              For security, password resets are handled by your administrator after verifying your identity. Contact your administrator — they will issue a temporary password that you must change on your next sign-in.
            </DialogDescription>
          </DialogHeader>
        </DialogContent>
      </Dialog>
    </AuthShell>
  );
}
