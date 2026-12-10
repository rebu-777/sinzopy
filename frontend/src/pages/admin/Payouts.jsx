import { useEffect, useRef, useState } from "react";
import { Eye, Loader2, Send } from "lucide-react";
import { toast } from "sonner";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { PageHeader } from "@/components/AdminLayout";
import { Card, Mono, Pager } from "@/components/Common";
import { StatusBadge } from "@/components/StatusBadge";
import { TxnDetailSheet } from "@/components/TxnDetailSheet";
import { EmptyRow, FilterBar, PAYOUT_STATUSES, Td, Th, useFilters, useGateways, usePaged } from "@/components/TxnFilters";
import { api, errMsg, newIdempotencyKey } from "@/lib/api";
import { dt, money } from "@/lib/format";
import { useAuth } from "@/context/AuthContext";
import { PayoutGatewaySelect, usePayoutGateways } from "@/components/PayoutGatewaySelect";

const EMPTY = { method: "BANK", upi_id: "", beneficiary_id: "new", beneficiary_name: "", account_no: "", account_confirm: "", ifsc: "", bank_name: "", mobile: "", amount: "", remarks: "", reference: "", save_beneficiary: true };
const IFSC = /^[A-Z]{4}0[A-Z0-9]{6}$/;
const UPI = /^[A-Za-z0-9._-]{2,64}@[A-Za-z][A-Za-z0-9.-]{1,64}$/;
const METHOD_NAME = { BANK: "Bank transfer", UPI: "UPI" };

function validate(f) {
  const e = {};
  if (f.beneficiary_id === "new") {
    if (f.beneficiary_name.trim().length < 3) e.beneficiary_name = "Enter the account holder's name";
    if (f.method === "UPI") {
      if (!UPI.test(f.upi_id.trim())) e.upi_id = "Format: name@bank";
    } else {
      if (!/^\d{6,20}$/.test(f.account_no)) e.account_no = "6–20 digits";
      if (f.account_no !== f.account_confirm) e.account_confirm = "Account numbers don't match";
      if (!IFSC.test(f.ifsc)) e.ifsc = "Format: ABCD0123456";
      if (f.bank_name.trim().length < 2) e.bank_name = "Bank name required";
    }
    if (f.mobile && !/^\+?\d{10,15}$/.test(f.mobile)) e.mobile = "Invalid mobile";
  }
  if (!/^\d+(\.\d{1,2})?$/.test(f.amount) || Number(f.amount) <= 0) e.amount = "Enter a valid amount (max 2 decimals)";
  return e;
}

const Field = ({ label, error, children }) => (
  <div className="space-y-1.5"><Label className="text-xs">{label}</Label>{children}{error && <p className="text-[11px] text-red-700">{error}</p>}</div>
);

function PayoutForm({ onDone }) {
  const { user } = useAuth();
  const pg = usePayoutGateways();
  const activeGw = pg.gw;
  const [f, setF] = useState(EMPTY);
  const [errors, setErrors] = useState({});
  const [bens, setBens] = useState([]);
  const [confirm, setConfirm] = useState(false);
  const [auth, setAuth] = useState({ password: "", mfa_code: "" });
  const [busy, setBusy] = useState(false);
  const idem = useRef(null);
  useEffect(() => { api.get("/admin/beneficiaries").then((r) => setBens(r.data)).catch(() => {}); }, []);
  const set = (k, v) => { idem.current = null; setF({ ...f, [k]: v }); };
  const methods = activeGw?.payout_methods || ["BANK"];
  const method = methods.includes(f.method) ? f.method : methods[0];
  const shownBens = bens.filter((b) => (b.method || "BANK") === method);
  const ben = shownBens.find((b) => b.id === f.beneficiary_id);
  const benId = ben ? f.beneficiary_id : "new";

  const review = () => {
    const e = validate({ ...f, method, beneficiary_id: benId });
    setErrors(e);
    if (Object.keys(e).length === 0) { idem.current = idem.current || newIdempotencyKey(); setConfirm(true); }
  };

  const submit = async () => {
    setBusy(true);
    try {
      const body = { amount: Number(f.amount).toFixed(2), remarks: f.remarks || null, reference: f.reference || null, confirm: true, gateway_id: pg.gwId, ...auth,
        ...(benId !== "new" ? { beneficiary_id: benId } : { method, beneficiary_name: f.beneficiary_name, mobile: f.mobile || null, save_beneficiary: f.save_beneficiary,
          ...(method === "UPI" ? { upi_id: f.upi_id.trim() } : { account_no: f.account_no, ifsc: f.ifsc, bank_name: f.bank_name }) }) };
      const { data } = await api.post("/admin/payouts/create", body, { headers: { "Idempotency-Key": idem.current } });
      if (data.error) toast.warning(data.error); else toast.success(`Payout ${data.payout.order_id} submitted — awaiting gateway confirmation`);
      setConfirm(false); setF(EMPTY); setAuth({ password: "", mfa_code: "" }); idem.current = null;
      api.get("/admin/beneficiaries").then((r) => setBens(r.data)).catch(() => {});
      onDone();
    } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };

  const show = ben ? { name: ben.name, acct: ben.account_masked, ifsc: ben.ifsc, bank: ben.bank_name }
    : method === "UPI" ? { name: f.beneficiary_name, acct: f.upi_id.trim() } : { name: f.beneficiary_name, acct: f.account_no, ifsc: f.ifsc, bank: f.bank_name };
  return (
    <Card className="p-5" data-testid="payout-form">
      <div className="flex items-center justify-between mb-4">
        <h2 className="font-semibold">Create payout</h2>
        <span className="text-xs text-slate-500" data-testid="payout-method-label">{METHOD_NAME[method]}</span>
      </div>
      <div className="space-y-3">
        <PayoutGatewaySelect {...pg} />
        <Field label="Payout method">
          <Select value={method} onValueChange={(v) => set("method", v)}>
            <SelectTrigger data-testid="payout-method-select"><SelectValue /></SelectTrigger>
            <SelectContent>{methods.map((m) => <SelectItem key={m} value={m} data-testid={`payout-method-option-${m}`}>{METHOD_NAME[m] || m}</SelectItem>)}</SelectContent>
          </Select>
        </Field>
        <Field label="Beneficiary">
          <Select value={benId} onValueChange={(v) => set("beneficiary_id", v)}>
            <SelectTrigger data-testid="payout-beneficiary-select"><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectItem value="new">+ New beneficiary</SelectItem>
              {shownBens.map((b) => <SelectItem key={b.id} value={b.id}>{[b.name, b.account_masked, b.ifsc].filter(Boolean).join(" · ")}</SelectItem>)}
            </SelectContent>
          </Select>
        </Field>
        {benId === "new" && <>
          <Field label="Beneficiary name" error={errors.beneficiary_name}><Input data-testid="payout-name-input" value={f.beneficiary_name} onChange={(e) => set("beneficiary_name", e.target.value)} /></Field>
          {method === "UPI" && <Field label="UPI ID" error={errors.upi_id}><Input data-testid="payout-upi-input" className="font-mono" placeholder="name@bank" value={f.upi_id} onChange={(e) => set("upi_id", e.target.value.replace(/\s/g, ""))} /></Field>}
          {method === "BANK" && <><div className="grid grid-cols-2 gap-3">
            <Field label="Account number" error={errors.account_no}><Input data-testid="payout-account-input" inputMode="numeric" className="font-mono" value={f.account_no} onChange={(e) => set("account_no", e.target.value.replace(/\D/g, ""))} /></Field>
            <Field label="Confirm account" error={errors.account_confirm}><Input data-testid="payout-account-confirm-input" inputMode="numeric" className="font-mono" value={f.account_confirm} onChange={(e) => set("account_confirm", e.target.value.replace(/\D/g, ""))} onPaste={(e) => e.preventDefault()} /></Field>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <Field label="IFSC" error={errors.ifsc}><Input data-testid="payout-ifsc-input" className="font-mono uppercase" maxLength={11} value={f.ifsc} onChange={(e) => set("ifsc", e.target.value.toUpperCase().replace(/[^A-Z0-9]/g, ""))} /></Field>
            <Field label="Bank name" error={errors.bank_name}><Input data-testid="payout-bank-input" value={f.bank_name} onChange={(e) => set("bank_name", e.target.value)} /></Field>
          </div></>}
          <Field label="Mobile (optional)" error={errors.mobile}><Input data-testid="payout-mobile-input" value={f.mobile} onChange={(e) => set("mobile", e.target.value)} /></Field>
          <label className="flex items-center gap-2 text-xs text-slate-600"><Checkbox checked={f.save_beneficiary} onCheckedChange={(v) => set("save_beneficiary", !!v)} data-testid="payout-save-beneficiary" />Save beneficiary (stored encrypted)</label>
        </>}
        <Field label="Amount (₹)" error={errors.amount}><Input data-testid="payout-amount-input" inputMode="decimal" className="tnum text-lg font-semibold" placeholder="0.00" value={f.amount} onChange={(e) => /^\d{0,9}(\.\d{0,2})?$/.test(e.target.value) && set("amount", e.target.value)} /></Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Remarks"><Input data-testid="payout-remarks-input" value={f.remarks} onChange={(e) => set("remarks", e.target.value)} maxLength={200} /></Field>
          <Field label="Reference"><Input data-testid="payout-reference-input" value={f.reference} onChange={(e) => set("reference", e.target.value)} maxLength={100} /></Field>
        </div>
        <Button onClick={review} disabled={!pg.gwId} className="w-full h-11 bg-[#0353a4] hover:bg-[#02366d] font-semibold" data-testid="payout-review-button"><Send className="h-4 w-4 mr-2" />Review payout</Button>
      </div>
      <Dialog open={confirm} onOpenChange={(o) => !busy && setConfirm(o)}>
        <DialogContent data-testid="payout-confirm-dialog">
          <DialogHeader>
            <DialogTitle>Confirm payout</DialogTitle>
            <DialogDescription>This sends real money from your {activeGw?.name} merchant balance. It cannot be undone.</DialogDescription>
          </DialogHeader>
          <div className="rounded-lg bg-slate-50 border border-slate-200 p-4 space-y-2 text-sm">
            <div className="text-3xl font-semibold tnum" data-testid="payout-confirm-amount">{money(f.amount)}</div>
            <div className="flex justify-between"><span className="text-slate-500">Beneficiary</span><b>{show.name}</b></div>
            <div className="flex justify-between"><span className="text-slate-500">Method</span><span data-testid="payout-confirm-method">{METHOD_NAME[method]}</span></div>
            <div className="flex justify-between"><span className="text-slate-500">{method === "UPI" ? "UPI ID" : "Account"}</span><Mono>{show.acct}</Mono></div>
            {method === "BANK" && <><div className="flex justify-between"><span className="text-slate-500">IFSC</span><Mono>{show.ifsc}</Mono></div>
            <div className="flex justify-between"><span className="text-slate-500">Bank</span><span>{show.bank}</span></div></>}
            <div className="flex justify-between"><span className="text-slate-500">Gateway</span><span>{activeGw?.name}</span></div>
          </div>
          <div className="grid gap-3">
            <Field label="Your admin password"><Input type="password" data-testid="payout-confirm-password" value={auth.password} onChange={(e) => setAuth({ ...auth, password: e.target.value })} /></Field>
            {user?.mfa_enabled && <Field label="Authenticator code"><Input data-testid="payout-confirm-mfa" value={auth.mfa_code} onChange={(e) => setAuth({ ...auth, mfa_code: e.target.value })} /></Field>}
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setConfirm(false)} disabled={busy} data-testid="payout-cancel-button">Cancel</Button>
            <Button onClick={submit} disabled={busy || !auth.password} className="bg-[#0353a4] hover:bg-[#02366d]" data-testid="payout-submit-button">
              {busy ? <Loader2 className="h-4 w-4 mr-2 animate-spin" /> : null}Confirm & send
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </Card>
  );
}

export default function Payouts() {
  const [f, setF, params] = useFilters();
  const list = usePaged("/admin/payouts", params);
  const gateways = useGateways();
  const [open, setOpen] = useState(null);
  return (
    <div>
      <PageHeader title="Payout Management" subtitle="Admin-only payouts by bank transfer or UPI, depending on the gateway. Final status is confirmed by the gateway, never assumed." />
      <div className="grid xl:grid-cols-[400px_1fr] gap-5 items-start">
        <PayoutForm onDone={list.reload} />
        <Card className="min-w-0">
          <FilterBar f={f} setF={setF} statuses={PAYOUT_STATUSES} gateways={gateways} exportKind="payout" exportParams={params} placeholder="Search payout ID, beneficiary, reference, UTR…" />
          <div className="overflow-x-auto">
            <table className="w-full" data-testid="payouts-table">
              <thead><tr><Th>Payout ID</Th><Th>Beneficiary</Th><Th>Account</Th><Th>Amount</Th><Th>Gateway</Th><Th>Status</Th><Th>UTR</Th><Th>Created</Th><Th></Th></tr></thead>
              <tbody className="divide-y divide-slate-100">
                {list.items.length === 0 && <EmptyRow cols={9} loading={list.loading} text="No payouts yet" />}
                {list.items.map((t) => (
                  <tr key={t.id} className="hover:bg-slate-50" data-testid={`payout-row-${t.id}`}>
                    <Td><Mono>{t.order_id}</Mono></Td>
                    <Td className="font-medium">{t.beneficiary_name}</Td>
                    <Td><Mono>{t.account_masked}</Mono> <Mono className="text-slate-400">{t.ifsc}</Mono></Td>
                    <Td className="font-semibold tnum">{money(t.amount)}</Td>
                    <Td>{t.gateway_name}</Td>
                    <Td><StatusBadge status={t.status} /></Td>
                    <Td><Mono>{t.utr}</Mono></Td>
                    <Td className="text-slate-500">{dt(t.created_at)}</Td>
                    <Td><button onClick={() => setOpen(t.id)} className="p-1.5 rounded-md text-slate-500 hover:bg-slate-100 hover:text-[#0353a4]" data-testid={`payout-view-${t.id}`}><Eye className="h-4 w-4" /></button></Td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Pager page={list.page} pageSize={list.pageSize} total={list.total} onPage={list.setPage} />
        </Card>
      </div>
      <TxnDetailSheet kind="payout" id={open} admin onClose={() => setOpen(null)} onUpdated={list.reload} />
    </div>
  );
}
