import { useState } from "react";
import { Link, Navigate } from "react-router-dom";
import { AlertTriangle, ArrowRight, CheckCircle2, Lock, Mail, User } from "lucide-react";
import { api, errMsg } from "@/lib/api";
import { useAuth } from "@/context/AuthContext";
import { HumanCheck } from "@/components/HumanCheck";
import { AuthShell } from "@/components/AuthShell";

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/;

function validate(f) {
  const e = {};
  if (!/^[a-z0-9_.-]{3,32}$/.test(f.username.trim().toLowerCase())) e.username = "3–32 characters: letters, numbers, . _ -";
  if (!EMAIL_RE.test(f.email.trim())) e.email = "Enter a valid email address";
  if (f.password.length < 8 || !/[A-Za-z]/.test(f.password) || !/\d/.test(f.password)) e.password = "At least 8 characters with letters and numbers";
  return e;
}

export default function Signup() {
  const { user } = useAuth();
  const [f, setF] = useState({ username: "", email: "", password: "" });
  const [errors, setErrors] = useState({});
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState("");
  const [human, setHuman] = useState(() => sessionStorage.getItem("human_ok") === "1");

  if (user) return <Navigate to={user.role === "admin" ? "/admin" : "/app"} replace />;
  if (!human) return <HumanCheck onPass={() => setHuman(true)} />;

  const submit = async (e) => {
    e.preventDefault();
    const v = validate(f);
    setErrors(v);
    if (Object.keys(v).length) return;
    setBusy(true); setError("");
    try {
      const { data } = await api.post("/auth/register", { username: f.username.trim().toLowerCase(), email: f.email.trim().toLowerCase(), password: f.password });
      setDone(data.message);
    } catch (err) { setError(errMsg(err)); } finally { setBusy(false); }
  };

  const field = (k, label, Icon, props = {}) => (
    <div>
      <label className="auth-label" htmlFor={`su-${k}`}>{label}</label>
      <div className="auth-field">
        <Icon className="auth-icon" />
        <input id={`su-${k}`} data-testid={`signup-${k}-input`} className="auth-input" value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} {...props} />
      </div>
      {errors[k] && <p className="auth-note text-[var(--hot)]" data-testid={`signup-${k}-error`}>{errors[k]}</p>}
    </div>
  );

  return (
    <AuthShell>
      {done ? (
        <div className="py-6 text-center" data-testid="signup-success">
          <span className="lp-cut mx-auto grid h-16 w-16 place-items-center bg-[var(--lime)] text-black"><CheckCircle2 className="h-8 w-8" /></span>
          <h2 className="lp-display mt-6 text-2xl">Account created</h2>
          <p className="mt-3 text-sm leading-relaxed text-[var(--mute)]">{done}</p>
          <Link to="/login" className="lp-btn mt-8 justify-center" data-testid="signup-go-login">Go to log in<ArrowRight className="h-4 w-4" /></Link>
        </div>
      ) : (
        <form onSubmit={submit} noValidate data-testid="signup-form">
          <div className="auth-badge"><User className="h-3 w-3" />Player access</div>
          <h2 className="lp-display text-3xl leading-tight">Create your <span className="text-[var(--lime)]">account</span></h2>
          <p className="mt-2 text-sm leading-relaxed text-[var(--mute)]">Register to play. We review every new account before it goes live.</p>
          <div className="mt-8 space-y-5">
            {field("username", "Username", User, { autoComplete: "username", placeholder: "player_one" })}
            {field("email", "Email", Mail, { type: "email", autoComplete: "email", placeholder: "you@example.com" })}
            {field("password", "Password", Lock, { type: "password", autoComplete: "new-password", placeholder: "8+ chars, letters & numbers" })}
          </div>
          {error && <div className="auth-error" data-testid="signup-error"><AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />{error}</div>}
          <button type="submit" disabled={busy} data-testid="signup-submit-button" className="lp-btn mt-7 w-full justify-center">
            {busy ? "Creating…" : "Create account"}<ArrowRight className="h-4 w-4" />
          </button>
          <p className="auth-foot">Already registered? <Link to="/login" className="auth-link" data-testid="signup-login-link">Log in</Link></p>
        </form>
      )}
    </AuthShell>
  );
}
