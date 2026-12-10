import { useRef, useState } from "react";
import { Check, Send, X } from "lucide-react";
import { toast } from "sonner";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Button } from "@/components/ui/button";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { PageHeader } from "@/components/AdminLayout";
import { Card, Mono, Pager } from "@/components/Common";
import { StatusBadge } from "@/components/StatusBadge";
import { EmptyRow, Td, Th, usePaged } from "@/components/TxnFilters";
import { api, errMsg, newIdempotencyKey } from "@/lib/api";
import { dt, money } from "@/lib/format";
import { useAuth } from "@/context/AuthContext";
import { PayoutGatewaySelect, usePayoutGateways } from "@/components/PayoutGatewaySelect";

function PayDialog({ wr, onClose, onDone }) {
  const { user } = useAuth();
  const [auth, setAuth] = useState({ password: "", mfa_code: "" });
  const [busy, setBusy] = useState(false);
  const idem = useRef(null);
  const pg = usePayoutGateways();
  const go = async () => {
    idem.current = idem.current || newIdempotencyKey();
    setBusy(true);
    try {
      const { data } = await api.post("/admin/payouts/create", { amount: wr.amount, withdrawal_request_id: wr.id, gateway_id: pg.gwId, confirm: true, password: auth.password, mfa_code: auth.mfa_code || undefined }, { headers: { "Idempotency-Key": idem.current } });
      data.error ? toast.warning(data.error) : toast.success("Payout submitted");
      idem.current = null; setAuth({ password: "", mfa_code: "" }); onDone(); onClose();
    } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  return (
    <Dialog open={!!wr} onOpenChange={(o) => !o && onClose()}>
      <DialogContent data-testid="wr-pay-dialog">
        <DialogHeader><DialogTitle>Send payout {wr && money(wr.amount)}</DialogTitle>
          <DialogDescription>To {wr?.beneficiary.name} · {wr?.beneficiary.account_masked} · {wr?.beneficiary.ifsc}. This moves real money through the gateway selected below.</DialogDescription></DialogHeader>
        <div className="space-y-3">
          <PayoutGatewaySelect {...pg} />
          <div className="space-y-1.5"><Label className="text-xs">Confirm your password</Label><Input type="password" data-testid="wr-pay-password" value={auth.password} onChange={(e) => setAuth({ ...auth, password: e.target.value })} /></div>
          {user?.mfa_enabled && <div className="space-y-1.5"><Label className="text-xs">Authenticator code</Label><Input inputMode="numeric" maxLength={6} data-testid="wr-pay-mfa" value={auth.mfa_code} onChange={(e) => setAuth({ ...auth, mfa_code: e.target.value.replace(/\D/g, "") })} /></div>}
        </div>
        <DialogFooter><Button variant="outline" onClick={onClose}>Cancel</Button><Button onClick={go} disabled={busy || !auth.password || !pg.gwId} className="bg-[#0353a4] hover:bg-[#02366d]" data-testid="wr-pay-confirm">{busy ? "Sending…" : "Confirm & send"}</Button></DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export default function Withdrawals() {
  const [status, setStatus] = useState("all");
  const list = usePaged("/admin/withdrawal-requests", status !== "all" ? { status } : {});
  const [pay, setPay] = useState(null);
  const act = async (w, a) => {
    const reason = a === "reject" ? window.prompt("Reason for rejection (optional)") : undefined;
    if (a === "reject" && reason === null) return;
    try { await api.post(`/admin/withdrawal-requests/${w.id}/${a}`, a === "reject" ? { reason } : {}); toast.success(`Request ${a === "approve" ? "approved" : a === "reject" ? "rejected" : "reopened"}`); list.reload(); } catch (e) { toast.error(errMsg(e)); }
  };
  return (
    <div>
      <PageHeader title="Withdrawal Requests" subtitle="Review user requests, then send the payout as admin. Users cannot trigger payouts themselves." />
      <Card>
        <div className="p-4 border-b border-slate-200">
          <Select value={status} onValueChange={setStatus}>
            <SelectTrigger className="w-[200px] h-[38px]" data-testid="wr-status-filter"><SelectValue /></SelectTrigger>
            <SelectContent><SelectItem value="all">All requests</SelectItem><SelectItem value="REQUESTED">Awaiting review</SelectItem><SelectItem value="APPROVED">Approved, not paid</SelectItem><SelectItem value="REJECTED">Rejected</SelectItem></SelectContent>
          </Select>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full" data-testid="wr-table">
            <thead><tr><Th>Reference</Th><Th>User</Th><Th>Amount</Th><Th>Beneficiary</Th><Th>Status</Th><Th>Requested</Th><Th></Th></tr></thead>
            <tbody className="divide-y divide-slate-100">
              {list.items.length === 0 && <EmptyRow cols={7} loading={list.loading} text="No withdrawal requests" />}
              {list.items.map((w) => (
                <tr key={w.id} data-testid={`wr-row-${w.reference}`}>
                  <Td><Mono>{w.reference}</Mono></Td><Td>{w.username}</Td><Td className="font-semibold tnum">{money(w.amount)}</Td>
                  <Td>{w.beneficiary.name} · {w.beneficiary.account_masked} · {w.beneficiary.bank_name}</Td>
                  <Td><StatusBadge status={w.status} />{w.payout_order_id && <div className="text-[11px] font-mono text-slate-500 mt-1">{w.payout_order_id}</div>}</Td>
                  <Td className="text-slate-500">{dt(w.created_at)}</Td>
                  <Td>
                    <div className="flex gap-2">
                      {w.status === "REQUESTED" && <Button size="sm" variant="outline" onClick={() => act(w, "approve")} data-testid={`wr-approve-${w.reference}`}><Check className="h-3.5 w-3.5 mr-1" />Approve</Button>}
                      {w.status === "REQUESTED" && <Button size="sm" variant="outline" className="text-red-700" onClick={() => act(w, "reject")} data-testid={`wr-reject-${w.reference}`}><X className="h-3.5 w-3.5 mr-1" />Reject</Button>}
                      {w.status === "APPROVED" && !w.payout_id && <Button size="sm" className="bg-[#0353a4] hover:bg-[#02366d]" onClick={() => setPay(w)} data-testid={`wr-pay-${w.reference}`}><Send className="h-3.5 w-3.5 mr-1" />Send payout</Button>}
                      {["FAILED", "CANCELLED"].includes(w.status) && w.payout_id && <Button size="sm" variant="outline" onClick={() => act(w, "reopen")} data-testid={`wr-reopen-${w.reference}`}>Reopen</Button>}
                    </div>
                  </Td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <Pager page={list.page} pageSize={list.pageSize} total={list.total} onPage={list.setPage} />
      </Card>
      <PayDialog wr={pay} onClose={() => setPay(null)} onDone={list.reload} />
    </div>
  );
}
