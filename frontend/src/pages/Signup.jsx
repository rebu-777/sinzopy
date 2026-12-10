import { useState } from "react";
import { Link, Navigate } from "react-router-dom";
import { CheckCircle2, Lock, Mail, User } from "lucide-react";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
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
    <div className="space-y-1.5">
      <Label htmlFor={`su-${k}`}>{label}</Label>
      <div className="relative">
        <Icon className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-slate-400" />
        <Input id={`su-${k}`} data-testid={`signup-${k}-input`} className="pl-9 h-11 bg-white" value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} {...props} />
      </div>
      {errors[k] && <p className="text-xs text-red-700" data-testid={`signup-${k}-error`}>{errors[k]}</p>}
    </div>
  );

  return (
    <AuthShell>
      {done ? (
        <div className="text-center py-4" data-testid="signup-success">
          <CheckCircle2 className="h-12 w-12 text-emerald-600 mx-auto" />
          <h2 className="text-xl font-semibold mt-4">Account created</h2>
          <p className="text-sm text-slate-600 mt-2 leading-relaxed">{done}</p>
          <Link to="/login" className="inline-block mt-6 text-[#0353a4] font-semibold hover:underline" data-testid="signup-go-login">Go to log in</Link>
        </div>
      ) : (
        <form onSubmit={submit} noValidate data-testid="signup-form">
          <h2 className="text-2xl font-semibold tracking-tight">Create account</h2>
          <p className="text-sm text-slate-500 mt-1 mb-7">Sign up to get started.</p>
          <div className="space-y-4">
            {field("username", "Username", User, { autoComplete: "username" })}
            {field("email", "Email", Mail, { type: "email", autoComplete: "email" })}
            {field("password", "Password", Lock, { type: "password", autoComplete: "new-password" })}
          </div>
          {error && <div className="mt-4 rounded-md bg-red-50 border border-red-200 px-3 py-2 text-sm text-red-800" data-testid="signup-error">{error}</div>}
          <Button type="submit" disabled={busy} data-testid="signup-submit-button" className="w-full h-11 mt-6 bg-[#0353a4] hover:bg-[#02366d] font-semibold">{busy ? "Creating…" : "Create account"}</Button>
          <p className="mt-6 text-sm text-slate-600 text-center">Already registered? <Link to="/login" className="text-[#0353a4] font-semibold hover:underline" data-testid="signup-login-link">Log in</Link></p>
        </form>
      )}
    </AuthShell>
  );
}
