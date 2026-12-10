import { useCallback, useEffect, useState } from "react";
import { History, KeyRound, Plus, Power, Wallet } from "lucide-react";
import { toast } from "sonner";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { PageHeader } from "@/components/AdminLayout";
import { Card } from "@/components/Common";
import { StatusBadge } from "@/components/StatusBadge";
import { EmptyRow, Td, Th } from "@/components/TxnFilters";
import { api, errMsg } from "@/lib/api";
import { dt, money } from "@/lib/format";

const EMPTY = { username: "", email: "", full_name: "", password: "" };

function Field({ id, label, ...rest }) {
  return <div className="space-y-1.5"><Label htmlFor={id}>{label}</Label><Input id={id} data-testid={`demo-form-${id}`} {...rest} /></div>;
}

function CreateDialog({ open, onOpenChange, onDone }) {
  const [f, setF] = useState(EMPTY);
  const [busy, setBusy] = useState(false);
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });
  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    try {
      await api.post("/admin/demo-users", f);
      toast.success("Demo-ID created");
      setF(EMPTY);
      onDone();
    } catch (err) { toast.error(errMsg(err)); } finally { setBusy(false); }
  };
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent data-testid="demo-create-dialog">
        <DialogHeader><DialogTitle>New Demo-ID</DialogTitle><DialogDescription>Demo-ID accounts play games with the balance you load for them. They cannot deposit or withdraw.</DialogDescription></DialogHeader>
        <form onSubmit={submit} className="space-y-4">
          <Field id="username" label="Username" value={f.username} onChange={set("username")} required />
          <Field id="email" label="Email" type="email" value={f.email} onChange={set("email")} required />
          <Field id="full_name" label="Full name (optional)" value={f.full_name} onChange={set("full_name")} />
          <Field id="password" label="Password" type="password" value={f.password} onChange={set("password")} required minLength={8} />
          <DialogFooter><Button type="submit" disabled={busy} data-testid="demo-form-submit">{busy ? "Creating…" : "Create Demo-ID"}</Button></DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function PasswordDialog({ target, onClose }) {
  const [pw, setPw] = useState("");
  const submit = async (e) => {
    e.preventDefault();
    try {
      await api.post(`/admin/demo-users/${target.id}/password`, { password: pw });
      toast.success("Password reset");
      setPw("");
      onClose();
    } catch (err) { toast.error(errMsg(err)); }
  };
  return (
    <Dialog open={!!target} onOpenChange={(o) => !o && onClose()}>
      <DialogContent data-testid="demo-password-dialog">
        <DialogHeader><DialogTitle>Reset password</DialogTitle><DialogDescription>{target?.username} will be signed out everywhere.</DialogDescription></DialogHeader>
        <form onSubmit={submit} className="space-y-4">
          <Field id="new_password" label="New password" type="password" value={pw} onChange={(e) => setPw(e.target.value)} required minLength={8} />
          <DialogFooter><Button type="submit" data-testid="demo-password-submit">Reset password</Button></DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function BalanceDialog({ target, onClose, onDone }) {
  const [amt, setAmt] = useState("");
  const [busy, setBusy] = useState(false);
  const apply = async (sign) => {
    if (!/^\d{1,7}(\.\d{1,2})?$/.test(amt.trim()) || Number(amt) <= 0) { toast.error("Enter an amount greater than zero, e.g. 500"); return; }
    setBusy(true);
    try {
      await api.post(`/admin/demo-users/${target.id}/balance`, { amount: sign + amt.trim() });
      toast.success(sign ? "Balance subtracted" : "Balance added");
      setAmt("");
      onDone();
    } catch (err) { toast.error(errMsg(err)); } finally { setBusy(false); }
  };
  return (
    <Dialog open={!!target} onOpenChange={(o) => !o && onClose()}>
      <DialogContent data-testid="demo-balance-dialog">
        <DialogHeader><DialogTitle>Game balance</DialogTitle><DialogDescription>{target?.username} has {money(target?.game_balance || 0)}. Enter an amount, then choose Add or Subtract.</DialogDescription></DialogHeader>
        <form onSubmit={(e) => { e.preventDefault(); apply(""); }} className="space-y-4">
          <Field id="balance_amount" label="Amount (₹)" value={amt} onChange={(e) => setAmt(e.target.value)} placeholder="e.g. 500" inputMode="decimal" />
          <DialogFooter className="gap-2">
            <Button type="button" variant="outline" className="border-red-300 text-red-700 hover:bg-red-50" disabled={busy} onClick={() => apply("-")} data-testid="demo-balance-subtract">Subtract</Button>
            <Button type="submit" disabled={busy} data-testid="demo-balance-submit">Add</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function HistoryDialog({ target, onClose }) {
  const [h, setH] = useState(null);
  useEffect(() => {
    setH(null);
    if (target) api.get(`/admin/demo-users/${target.id}/history`).then((r) => setH(r.data)).catch((e) => { toast.error(errMsg(e)); onClose(); });
  }, [target, onClose]);
  return (
    <Dialog open={!!target} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-3xl" data-testid="demo-history-dialog">
        <DialogHeader><DialogTitle>Play history · {target?.username}</DialogTitle><DialogDescription>Current balance {money(h?.balance || 0)}. Days are in India time. Net is wins minus bets for the player.</DialogDescription></DialogHeader>
        <div className="max-h-[65vh] space-y-6 overflow-y-auto">
          <table className="w-full" data-testid="demo-history-days">
            <thead><tr><Th>Day</Th><Th>Rounds</Th><Th>Bets</Th><Th>Wins</Th><Th>Net</Th></tr></thead>
            <tbody className="divide-y divide-slate-100">
              {(!h || h.days.length === 0) && <EmptyRow cols={5} loading={!h} text="No bets yet" />}
              {h?.days.map((d) => (
                <tr key={d.date} data-testid={`demo-history-day-${d.date}`}>
                  <Td className="font-medium">{d.date}</Td><Td>{d.rounds}</Td><Td className="font-mono">{money(d.bets)}</Td><Td className="font-mono">{money(d.wins)}</Td>
                  <Td className={`font-mono ${Number(d.net) > 0 ? "text-emerald-700" : Number(d.net) < 0 ? "text-red-700" : ""}`}>{money(d.net)}</Td>
                </tr>
              ))}
            </tbody>
          </table>
          {h?.rounds.length > 0 && (
            <div>
              <div className="mb-2 text-sm font-semibold">Last {h.rounds.length} rounds</div>
              <table className="w-full" data-testid="demo-history-rounds">
                <thead><tr><Th>Time</Th><Th>Game</Th><Th>Bet</Th><Th>Win</Th><Th>Balance after</Th><Th>Result</Th></tr></thead>
                <tbody className="divide-y divide-slate-100">
                  {h.rounds.map((r) => (
                    <tr key={r.id}>
                      <Td className="text-slate-600">{dt(r.created_at)}</Td><Td>{r.game}</Td><Td className="font-mono">{money(r.bet)}</Td><Td className="font-mono">{money(r.win)}</Td>
                      <Td className="font-mono">{r.balance_after ? money(r.balance_after) : "—"}</Td><Td>{r.accepted ? "Accepted" : "Refused"}</Td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}

export default function DemoIds() {
  const [histTarget, setHistTarget] = useState(null);
  const closeHist = useCallback(() => setHistTarget(null), []);
  const [balTarget, setBalTarget] = useState(null);
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [creating, setCreating] = useState(false);
  const [pwTarget, setPwTarget] = useState(null);
  const load = useCallback(() => {
    api.get("/admin/demo-users").then((r) => setItems(r.data.items)).catch((e) => toast.error(errMsg(e))).finally(() => setLoading(false));
  }, []);
  useEffect(() => { load(); }, [load]);
  const toggle = async (u) => {
    try {
      await api.post(`/admin/demo-users/${u.id}/status`, { status: u.status === "ACTIVE" ? "INACTIVE" : "ACTIVE" });
      load();
    } catch (e) { toast.error(errMsg(e)); }
  };

  return (
    <div>
      <PageHeader title="Demo-ID Accounts" subtitle="Gaming accounts. They play with the balance you load here and have no deposit or withdrawal access.">
        <Button onClick={() => setCreating(true)} data-testid="demo-create-button"><Plus className="h-4 w-4 mr-1.5" />New Demo-ID</Button>
      </PageHeader>
      <Card>
        <div className="overflow-x-auto">
          <table className="w-full" data-testid="demo-table">
            <thead><tr><Th>Username</Th><Th>Full name</Th><Th>Email</Th><Th>Balance</Th><Th>Status</Th><Th>Created</Th><Th>Last login</Th><Th></Th></tr></thead>
            <tbody className="divide-y divide-slate-100">
              {items.length === 0 && <EmptyRow cols={8} loading={loading} text="No Demo-ID accounts yet" />}
              {items.map((u) => (
                <tr key={u.id} data-testid={`demo-row-${u.username}`}>
                  <Td className="font-medium">{u.username}</Td>
                  <Td>{u.full_name}</Td>
                  <Td className="text-slate-600">{u.email}</Td>
                  <Td className="font-mono" data-testid={`demo-balance-${u.username}`}>{money(u.game_balance || 0)}</Td>
                  <Td><StatusBadge status={u.status} testId={`demo-status-${u.username}`} /></Td>
                  <Td className="text-slate-600">{dt(u.created_at)}</Td>
                  <Td className="text-slate-600">{u.last_login_at ? dt(u.last_login_at) : "—"}</Td>
                  <Td className="text-right space-x-2">
                    <Button size="sm" variant="outline" onClick={() => setBalTarget(u)} data-testid={`demo-balance-button-${u.username}`}><Wallet className="h-3.5 w-3.5 mr-1" />Balance</Button>
                    <Button size="sm" variant="outline" onClick={() => setHistTarget(u)} data-testid={`demo-history-button-${u.username}`}><History className="h-3.5 w-3.5 mr-1" />History</Button>
                    <Button size="sm" variant="outline" onClick={() => setPwTarget(u)} data-testid={`demo-reset-${u.username}`}><KeyRound className="h-3.5 w-3.5 mr-1" />Password</Button>
                    <Button size="sm" variant="outline" onClick={() => toggle(u)} data-testid={`demo-toggle-${u.username}`}><Power className="h-3.5 w-3.5 mr-1" />{u.status === "ACTIVE" ? "Disable" : "Enable"}</Button>
                  </Td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
      <CreateDialog open={creating} onOpenChange={setCreating} onDone={() => { setCreating(false); load(); }} />
      <BalanceDialog target={balTarget} onClose={() => setBalTarget(null)} onDone={() => { setBalTarget(null); load(); }} />
      <HistoryDialog target={histTarget} onClose={closeHist} />
      <PasswordDialog target={pwTarget} onClose={() => setPwTarget(null)} />
    </div>
  );
}
