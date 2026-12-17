import { useState } from "react";
import { Link, Navigate, useNavigate } from "react-router-dom";
import { AlertTriangle, ArrowRight, KeyRound, Lock, User } from "lucide-react";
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
        <div className="auth-badge">{mfa ? <KeyRound className="h-3 w-3" /> : <Lock className="h-3 w-3" />}{mfa ? "Step 2 of 2" : "Secure sign-in"}</div>
        <h2 className="lp-display text-3xl leading-tight">{mfa ? "Verify it's you" : <>Welcome <span className="text-[var(--lime)]">back</span></>}</h2>
        <p className="mt-2 text-sm leading-relaxed text-[var(--mute)]">
          {mfa ? "Enter the 6-digit code from your authenticator app." : "Sign in to your Moongames account to keep playing."}
        </p>

        {!mfa ? (
          <div className="mt-8 space-y-5">
            <div>
              <label className="auth-label" htmlFor="username">Username or email</label>
              <div className="auth-field">
                <User className="auth-icon" />
                <input id="username" autoComplete="username" data-testid="login-username-input" className="auth-input"
                  placeholder="you@example.com" value={form.username} onChange={(e) => setForm({ ...form, username: e.target.value })} required />
              </div>
            </div>
            <div>
              <label className="auth-label" htmlFor="password">Password</label>
              <div className="auth-field">
                <Lock className="auth-icon" />
                <input id="password" type="password" autoComplete="current-password" data-testid="login-password-input" className="auth-input"
                  placeholder="••••••••" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} required />
              </div>
            </div>
          </div>
        ) : (
          <div className="mt-8">
            <label className="auth-label" htmlFor="mfa">Authenticator code</label>
            <div className="auth-field">
              <input id="mfa" inputMode="numeric" autoFocus maxLength={6} data-testid="login-mfa-input" className="auth-input code"
                placeholder="000000" value={form.mfa_code} onChange={(e) => setForm({ ...form, mfa_code: e.target.value.replace(/\D/g, "") })} required />
            </div>
            <p className="auth-note">The code refreshes every 30 seconds. Lost your device? Contact your administrator.</p>
          </div>
        )}

        {error && <div className="auth-error" data-testid="login-error"><AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />{error}</div>}

        <button type="submit" disabled={busy} data-testid="login-submit-button" className="lp-btn mt-7 w-full justify-center">
          {busy ? "Signing in…" : mfa ? "Verify & sign in" : "Sign in"}<ArrowRight className="h-4 w-4" />
        </button>

        <div className="mt-4 flex items-center justify-between text-sm">
          {mfa ? <button type="button" className="auth-quiet" onClick={() => setMfa(false)}>← Back</button> : <span />}
          <button type="button" className="auth-quiet" onClick={() => setForgot(true)} data-testid="forgot-password-link">Forgot password?</button>
        </div>

        <p className="auth-foot">
          New here? <Link to="/signup" className="auth-link" data-testid="login-signup-link">Create an account</Link>
        </p>
      </form>
      <Dialog open={forgot} onOpenChange={setForgot}>
        <DialogContent className="auth-dialog" data-testid="forgot-password-dialog">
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
