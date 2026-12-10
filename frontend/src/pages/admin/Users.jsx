import { useEffect, useState } from "react";
import { Check, KeyRound, MoreHorizontal, Pencil, Plus, RotateCcw, Search, UserCheck, UserMinus, UserX, Eye, X } from "lucide-react";
import { toast } from "sonner";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Button } from "@/components/ui/button";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Sheet, SheetContent, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { PageHeader } from "@/components/AdminLayout";
import { Card, Mono, Pager } from "@/components/Common";
import { StatusBadge } from "@/components/StatusBadge";
import { EmptyRow, Td, Th, usePaged } from "@/components/TxnFilters";
import { api, errMsg } from "@/lib/api";
import { dt, money } from "@/lib/format";

const APPROVAL_STYLE = {
  PENDING_APPROVAL: "bg-amber-50 text-amber-800 border-amber-200", APPROVED: "bg-emerald-50 text-emerald-800 border-emerald-200",
  REJECTED: "bg-red-50 text-red-800 border-red-200", SUSPENDED: "bg-slate-100 text-slate-700 border-slate-300",
};
const ApprovalBadge = ({ u }) => (
  <span className={`inline-block rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${APPROVAL_STYLE[u.approval]}`} data-testid={`approval-badge-${u.username}`}>
    {u.signup_source === "self" ? u.approval.replace("_", " ") : "ADMIN CREATED"}
  </span>
);

const BLANK = { full_name: "", username: "", email: "", mobile: "", password: "", status: "ACTIVE" };

function UserDialog({ mode, user, onClose, onSaved }) {
  const [f, setF] = useState(BLANK);
  const [busy, setBusy] = useState(false);
  useEffect(() => { setF(user ? { ...BLANK, ...user, password: "" } : BLANK); }, [user, mode]);
  const save = async () => {
    setBusy(true);
    try {
      if (mode === "create") await api.post("/admin/users", { ...f, username: f.username.toLowerCase() });
      else await api.patch(`/admin/users/${user.id}`, { full_name: f.full_name, email: f.email, mobile: f.mobile });
      toast.success(mode === "create" ? "User created" : "User updated");
      onSaved(); onClose();
    } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  const fld = (k, l, props = {}) => (
    <div className="space-y-1.5"><Label className="text-xs">{l}</Label><Input data-testid={`user-form-${k}`} value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} {...props} /></div>
  );
  return (
    <Dialog open={!!mode} onOpenChange={(o) => !o && onClose()}>
      <DialogContent data-testid="user-dialog">
        <DialogHeader><DialogTitle>{mode === "create" ? "Create user" : "Edit user"}</DialogTitle>
          <DialogDescription>{mode === "create" ? "The user signs in with this username and temporary password, and must change it on first login." : "Username cannot be changed."}</DialogDescription></DialogHeader>
        <div className="grid sm:grid-cols-2 gap-3">
          {fld("full_name", "Full name")}
          {fld("username", "Username", { disabled: mode !== "create", placeholder: "lowercase, 3–32 chars" })}
          {fld("email", "Email", { type: "email" })}
          {fld("mobile", "Mobile number", { placeholder: "10–15 digits" })}
          {mode === "create" && fld("password", "Temporary password", { type: "text", placeholder: "min 8, letters + numbers" })}
          {mode === "create" && (
            <div className="space-y-1.5"><Label className="text-xs">Account status</Label>
              <Select value={f.status} onValueChange={(v) => setF({ ...f, status: v })}>
                <SelectTrigger data-testid="user-form-status"><SelectValue /></SelectTrigger>
                <SelectContent><SelectItem value="ACTIVE">Active</SelectItem><SelectItem value="INACTIVE">Inactive</SelectItem><SelectItem value="SUSPENDED">Suspended</SelectItem></SelectContent>
              </Select></div>
          )}
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>Cancel</Button>
          <Button onClick={save} disabled={busy} className="bg-[#0353a4] hover:bg-[#02366d]" data-testid="user-form-save">{busy ? "Saving…" : "Save"}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function ResetDialog({ user, onClose }) {
  const [pw, setPw] = useState("");
  const save = async () => {
    try { await api.post(`/admin/users/${user.id}/reset-password`, { new_password: pw }); toast.success("Temporary password set. User must change it on next sign-in."); setPw(""); onClose(); } catch (e) { toast.error(errMsg(e)); }
  };
  return (
    <Dialog open={!!user} onOpenChange={(o) => !o && onClose()}>
      <DialogContent data-testid="reset-password-dialog">
        <DialogHeader><DialogTitle>Reset password for {user?.username}</DialogTitle>
          <DialogDescription>Verify the user's identity before resetting. All their sessions will be signed out.</DialogDescription></DialogHeader>
        <Input data-testid="reset-password-input" placeholder="New temporary password" value={pw} onChange={(e) => setPw(e.target.value)} />
        <DialogFooter><Button variant="outline" onClick={onClose}>Cancel</Button><Button onClick={save} disabled={pw.length < 8} className="bg-[#0353a4] hover:bg-[#02366d]" data-testid="reset-password-save">Reset password</Button></DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function UserSheet({ id, onClose }) {
  const [u, setU] = useState(null);
  const [hist, setHist] = useState(null);
  useEffect(() => {
    setU(null); setHist(null);
    if (!id) return;
    api.get(`/admin/users/${id}`).then((r) => setU(r.data)).catch((e) => toast.error(errMsg(e)));
    api.get(`/admin/users/${id}/history`).then((r) => setHist(r.data)).catch(() => {});
  }, [id]);
  return (
    <Sheet open={!!id} onOpenChange={(o) => !o && onClose()}>
      <SheetContent className="w-full sm:max-w-lg overflow-y-auto" data-testid="user-detail-sheet">
        <SheetHeader><SheetTitle>User details</SheetTitle></SheetHeader>
        {!u ? <div className="py-10 text-center text-sm text-slate-500">Loading…</div> : (
          <div className="mt-4 space-y-5">
            <div><div className="text-xl font-semibold">{u.full_name}</div><div className="text-sm text-slate-500">@{u.username} · {u.email} · {u.mobile}</div>
              <div className="mt-2 flex gap-2 items-center"><StatusBadge status={u.status} /><Mono className="text-slate-400">{u.id}</Mono></div></div>
            <div className="grid grid-cols-3 gap-2">
              {[["Pay-Ins", u.payin_total], ["Successful", u.payin_success], ["Success amount", money(u.payin_success_amount)]].map(([l, v]) => (
                <div key={l} className="rounded-lg border border-slate-200 p-3"><div className="text-[11px] text-slate-500">{l}</div><div className="font-semibold tnum mt-1">{v}</div></div>
              ))}
            </div>
            {hist && hist.signup_source === "self" && (
              <div data-testid="approval-history">
                <div className="text-xs font-semibold uppercase tracking-wider text-slate-500 mb-2">Approval history</div>
                <div className="border border-slate-200 rounded-lg divide-y divide-slate-100 text-sm">
                  <div className="px-3 py-2 text-slate-600">Registered {dt(hist.registered_at)}</div>
                  {hist.history.map((h, i) => (
                    <div key={i} className="px-3 py-2"><span className="font-medium">{h.action}</span> → {h.to.replace("_", " ")} <span className="text-slate-500">by {h.by} · {dt(h.at)}{h.reason ? ` · ${h.reason}` : ""}</span></div>
                  ))}
                </div>
              </div>
            )}
            <div className="text-xs text-slate-500">Created {dt(u.created_at)} · Updated {dt(u.updated_at)} · Last login {dt(u.last_login_at)}</div>
            <div>
              <div className="text-xs font-semibold uppercase tracking-wider text-slate-500 mb-2">Recent Pay-In history</div>
              <div className="border border-slate-200 rounded-lg divide-y divide-slate-100">
                {u.recent_payins.length === 0 && <div className="p-4 text-sm text-slate-500 text-center">No pay-ins yet</div>}
                {u.recent_payins.map((t) => (
                  <div key={t.id} className="flex justify-between items-center px-3 py-2.5"><div><div className="font-semibold tnum text-sm">{money(t.amount)}</div><Mono className="text-slate-500">{t.order_id}</Mono></div><StatusBadge status={t.status} /></div>
                ))}
              </div>
            </div>
          </div>
        )}
      </SheetContent>
    </Sheet>
  );
}

export default function Users() {
  const [q, setQ] = useState("");
  const [dq, setDq] = useState("");
  const [status, setStatus] = useState("all");
  const [approval, setApproval] = useState("all");
  const [counts, setCounts] = useState(null);
  useEffect(() => { const t = setTimeout(() => setDq(q), 350); return () => clearTimeout(t); }, [q]);
  const list = usePaged("/admin/users", { ...(dq ? { q: dq } : {}), ...(status !== "all" ? { status } : {}), ...(approval !== "all" ? { approval } : {}) });
  useEffect(() => { api.get("/admin/user-counts").then((r) => setCounts(r.data)).catch(() => {}); }, [list.items]);
  const [dlg, setDlg] = useState({ mode: null, user: null });
  const [reset, setReset] = useState(null);
  const [view, setView] = useState(null);
  const setUserStatus = async (u, s) => {
    try { await api.patch(`/admin/users/${u.id}/status`, { status: s }); toast.success(`${u.username} is now ${s.toLowerCase()}`); list.reload(); } catch (e) { toast.error(errMsg(e)); }
  };
  const decide = async (u, action) => {
    try { await api.post(`/admin/users/${u.id}/${action}`, {}); toast.success(`${u.username}: ${action} done`); list.reload(); } catch (e) { toast.error(errMsg(e)); }
  };
  return (
    <div>
      <PageHeader title="User Management" subtitle="Approve new sign-ups here. Admin-created accounts work without approval.">
        <Button onClick={() => setDlg({ mode: "create", user: null })} className="bg-[#0353a4] hover:bg-[#02366d]" data-testid="create-user-button"><Plus className="h-4 w-4 mr-1.5" />Create user</Button>
      </PageHeader>
      {counts && (
        <div className="grid grid-cols-2 sm:grid-cols-5 gap-3 mb-4" data-testid="user-counts">
          {[["Total", counts.total, "all"], ["Approved", counts.approved, "APPROVED"], ["Pending", counts.pending, "PENDING_APPROVAL"], ["Rejected", counts.rejected, "REJECTED"], ["Suspended", counts.suspended, "SUSPENDED"]].map(([l, n, k]) => (
            <button key={l} onClick={() => setApproval(k)} data-testid={`count-${l.toLowerCase()}`} className={`rounded-lg border bg-white p-3 text-left transition-colors hover:border-[#0353a4] ${approval === k ? "border-[#0353a4]" : "border-slate-200"}`}>
              <div className="text-[11px] text-slate-500">{l}</div><div className="text-xl font-semibold tnum">{n}</div>
            </button>
          ))}
        </div>
      )}
      <Card>
        <div className="flex flex-col sm:flex-row gap-2 p-4 border-b border-slate-200">
          <div className="relative flex-1"><Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-slate-400" />
            <Input data-testid="users-search-input" className="pl-9 h-[38px]" placeholder="Search name, username, email, mobile…" value={q} onChange={(e) => setQ(e.target.value)} /></div>
          <Select value={approval} onValueChange={setApproval}>
            <SelectTrigger className="w-[180px] h-[38px]" data-testid="users-approval-filter"><SelectValue /></SelectTrigger>
            <SelectContent><SelectItem value="all">All approvals</SelectItem><SelectItem value="PENDING_APPROVAL">Pending approval</SelectItem><SelectItem value="APPROVED">Approved</SelectItem><SelectItem value="REJECTED">Rejected</SelectItem><SelectItem value="SUSPENDED">Suspended</SelectItem></SelectContent>
          </Select>
          <Select value={status} onValueChange={setStatus}>
            <SelectTrigger className="w-[160px] h-[38px]" data-testid="users-status-filter"><SelectValue /></SelectTrigger>
            <SelectContent><SelectItem value="all">All statuses</SelectItem><SelectItem value="ACTIVE">Active</SelectItem><SelectItem value="INACTIVE">Inactive</SelectItem><SelectItem value="SUSPENDED">Suspended</SelectItem></SelectContent>
          </Select>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full" data-testid="users-table">
            <thead><tr><Th>User ID</Th><Th>Full name</Th><Th>Username</Th><Th>Email</Th><Th>Mobile</Th><Th>Status</Th><Th>Approval</Th><Th>Registered</Th><Th>Pay-Ins</Th><Th>Successful</Th><Th>Success amount</Th><Th></Th></tr></thead>
            <tbody className="divide-y divide-slate-100">
              {list.items.length === 0 && <EmptyRow cols={12} loading={list.loading} text="No users yet — create the first one" />}
              {list.items.map((u) => (
                <tr key={u.id} className="hover:bg-slate-50" data-testid={`user-row-${u.username}`}>
                  <Td><Mono>{u.id.slice(0, 8)}…</Mono></Td>
                  <Td className="font-medium">{u.full_name}</Td>
                  <Td>{u.username}</Td>
                  <Td className="text-slate-600">{u.email}</Td>
                  <Td className="text-slate-600">{u.mobile}</Td>
                  <Td><StatusBadge status={u.status} testId={`user-status-${u.username}`} /></Td>
                  <Td><ApprovalBadge u={u} /></Td>
                  <Td className="text-slate-500">{dt(u.created_at)}</Td>
                  <Td className="tnum">{u.payin_total}</Td>
                  <Td className="tnum">{u.payin_success}</Td>
                  <Td className="tnum font-semibold">{money(u.payin_success_amount)}</Td>
                  <Td>
                    <DropdownMenu>
                      <DropdownMenuTrigger asChild><button className="p-1.5 rounded-md hover:bg-slate-100" data-testid={`user-actions-${u.username}`}><MoreHorizontal className="h-4 w-4" /></button></DropdownMenuTrigger>
                      <DropdownMenuContent align="end">
                        <DropdownMenuItem onClick={() => setView(u.id)} data-testid="user-action-view"><Eye className="h-4 w-4 mr-2" />View details</DropdownMenuItem>
                        <DropdownMenuItem onClick={() => setDlg({ mode: "edit", user: u })} data-testid="user-action-edit"><Pencil className="h-4 w-4 mr-2" />Edit</DropdownMenuItem>
                        <DropdownMenuItem onClick={() => setReset(u)} data-testid="user-action-reset"><KeyRound className="h-4 w-4 mr-2" />Reset password</DropdownMenuItem>
                        <DropdownMenuSeparator />
                        {u.signup_source === "self" && u.approval === "PENDING_APPROVAL" && <DropdownMenuItem onClick={() => decide(u, "approve")} data-testid="user-action-approve"><Check className="h-4 w-4 mr-2" />Approve</DropdownMenuItem>}
                        {u.signup_source === "self" && u.approval === "PENDING_APPROVAL" && <DropdownMenuItem onClick={() => decide(u, "reject")} className="text-red-700" data-testid="user-action-reject"><X className="h-4 w-4 mr-2" />Reject</DropdownMenuItem>}
                        {u.signup_source === "self" && u.approval === "APPROVED" && <DropdownMenuItem onClick={() => decide(u, "suspend")} className="text-red-700" data-testid="user-action-suspend-access"><UserX className="h-4 w-4 mr-2" />Suspend access</DropdownMenuItem>}
                        {u.signup_source === "self" && u.approval === "SUSPENDED" && <DropdownMenuItem onClick={() => decide(u, "reactivate")} data-testid="user-action-reactivate"><RotateCcw className="h-4 w-4 mr-2" />Reactivate</DropdownMenuItem>}
                        {u.status !== "ACTIVE" && <DropdownMenuItem onClick={() => setUserStatus(u, "ACTIVE")} data-testid="user-action-activate"><UserCheck className="h-4 w-4 mr-2" />Activate</DropdownMenuItem>}
                        {u.status !== "INACTIVE" && <DropdownMenuItem onClick={() => setUserStatus(u, "INACTIVE")} data-testid="user-action-deactivate"><UserMinus className="h-4 w-4 mr-2" />Deactivate</DropdownMenuItem>}
                        {u.signup_source !== "self" && u.status !== "SUSPENDED" && <DropdownMenuItem onClick={() => setUserStatus(u, "SUSPENDED")} className="text-red-700" data-testid="user-action-suspend"><UserX className="h-4 w-4 mr-2" />Suspend</DropdownMenuItem>}
                      </DropdownMenuContent>
                    </DropdownMenu>
                  </Td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <Pager page={list.page} pageSize={list.pageSize} total={list.total} onPage={list.setPage} />
      </Card>
      <UserDialog mode={dlg.mode} user={dlg.user} onClose={() => setDlg({ mode: null, user: null })} onSaved={list.reload} />
      <ResetDialog user={reset} onClose={() => setReset(null)} />
      <UserSheet id={view} onClose={() => setView(null)} />
    </div>
  );
}
