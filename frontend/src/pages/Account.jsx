import { useState } from "react";
import { toast } from "sonner";
import { ShieldCheck, ShieldOff } from "lucide-react";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/Common";
import { StatusBadge } from "@/components/StatusBadge";
import { api, errMsg } from "@/lib/api";
import { dt } from "@/lib/format";
import { useAuth } from "@/context/AuthContext";

function ChangePassword({ onDone }) {
  const [f, setF] = useState({ current_password: "", new_password: "", confirm: "" });
  const [busy, setBusy] = useState(false);
  const submit = async (e) => {
    e.preventDefault();
    if (f.new_password !== f.confirm) return toast.error("New passwords do not match");
    setBusy(true);
    try {
      await api.post("/auth/change-password", { current_password: f.current_password, new_password: f.new_password });
      toast.success("Password changed");
      setF({ current_password: "", new_password: "", confirm: "" });
      onDone?.();
    } catch (err) { toast.error(errMsg(err)); } finally { setBusy(false); }
  };
  return (
    <form onSubmit={submit} className="space-y-4" data-testid="change-password-form">
      {[["current_password", "Current password"], ["new_password", "New password"], ["confirm", "Confirm new password"]].map(([k, l]) => (
        <div key={k} className="space-y-1.5">
          <Label>{l}</Label>
          <Input type="password" value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} required data-testid={`cp-${k}-input`} />
        </div>
      ))}
      <p className="text-xs text-slate-500">Minimum 8 characters, with letters and numbers.</p>
      <Button type="submit" disabled={busy} className="bg-[#0353a4] hover:bg-[#02366d]" data-testid="cp-submit-button">{busy ? "Saving…" : "Change password"}</Button>
    </form>
  );
}

function MfaPanel() {
  const { user, refresh } = useAuth();
  const [setup, setSetup] = useState(null);
  const [code, setCode] = useState("");
  const [pw, setPw] = useState("");
  const start = async () => { try { setSetup((await api.post("/auth/mfa/setup")).data); } catch (e) { toast.error(errMsg(e)); } };
  const enable = async () => {
    try { await api.post("/auth/mfa/enable", { code }); toast.success("MFA enabled"); setSetup(null); setCode(""); refresh(); } catch (e) { toast.error(errMsg(e)); }
  };
  const disable = async () => {
    try { await api.post("/auth/mfa/disable", { password: pw, code }); toast.success("MFA disabled"); setPw(""); setCode(""); refresh(); } catch (e) { toast.error(errMsg(e)); }
  };
  if (user.mfa_enabled) {
    return (
      <div className="space-y-4" data-testid="mfa-panel">
        <div className="flex items-center gap-2 text-emerald-700 text-sm font-medium"><ShieldCheck className="h-4 w-4" />Two-factor authentication is on</div>
        <div className="grid sm:grid-cols-2 gap-3">
          <Input type="password" placeholder="Password" value={pw} onChange={(e) => setPw(e.target.value)} data-testid="mfa-disable-password" />
          <Input placeholder="6-digit code" value={code} onChange={(e) => setCode(e.target.value)} data-testid="mfa-disable-code" />
        </div>
        <Button variant="outline" onClick={disable} data-testid="mfa-disable-button"><ShieldOff className="h-4 w-4 mr-2" />Disable MFA</Button>
      </div>
    );
  }
  return (
    <div className="space-y-4" data-testid="mfa-panel">
      <p className="text-sm text-slate-600">Protect the admin account with an authenticator app (Google Authenticator, Authy, 1Password). Once on, sign-in and payouts require a code.</p>
      {!setup ? <Button onClick={start} className="bg-[#0353a4] hover:bg-[#02366d]" data-testid="mfa-setup-button">Set up MFA</Button> : (
        <div className="flex flex-col sm:flex-row gap-5 items-start">
          <img src={setup.qr} alt="MFA QR code" className="h-40 w-40 border border-slate-200 rounded-md" data-testid="mfa-qr" />
          <div className="space-y-3 flex-1">
            <div className="text-xs text-slate-500">Can't scan? Enter this key:</div>
            <code className="block text-xs bg-slate-100 rounded px-2 py-1.5 break-all" data-testid="mfa-secret">{setup.secret}</code>
            <Input placeholder="Enter 6-digit code" value={code} onChange={(e) => setCode(e.target.value)} data-testid="mfa-enable-code" />
            <Button onClick={enable} className="bg-[#0353a4] hover:bg-[#02366d]" data-testid="mfa-enable-button">Verify & enable</Button>
          </div>
        </div>
      )}
    </div>
  );
}

export default function Account() {
  const { user, refresh } = useAuth();
  return (
    <div className="max-w-3xl mx-auto space-y-6">
      <div className="rise">
        <h1 className="text-2xl font-semibold tracking-tight" data-testid="page-title">My account</h1>
        <p className="text-sm text-slate-500 mt-1">Profile details are managed by your administrator.</p>
      </div>
      {user.must_change_password && (
        <div className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900" data-testid="must-change-password-banner">
          You're using a temporary password. Please set a new password to continue.
        </div>
      )}
      <Card className="p-6">
        <div className="grid sm:grid-cols-2 gap-x-8 gap-y-4 text-sm" data-testid="profile-details">
          {[["Full name", user.full_name], ["Username", user.username], ["Email", user.email], ["Mobile", user.mobile || "—"], ["Role", user.role.toUpperCase()], ["Member since", dt(user.created_at)]].map(([l, v]) => (
            <div key={l}><div className="text-xs text-slate-500">{l}</div><div className="font-medium mt-0.5">{v}</div></div>
          ))}
          <div><div className="text-xs text-slate-500">Status</div><div className="mt-1"><StatusBadge status={user.status} /></div></div>
        </div>
      </Card>
      <Card className="p-6">
        <h2 className="font-semibold mb-4">Change password</h2>
        <ChangePassword onDone={refresh} />
      </Card>
      {user.role === "admin" && (
        <Card className="p-6">
          <h2 className="font-semibold mb-4">Two-factor authentication</h2>
          <MfaPanel />
        </Card>
      )}
    </div>
  );
}
