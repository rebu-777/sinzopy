import { useEffect, useState } from "react";
import { Navigate } from "react-router-dom";
import { toast } from "sonner";
import { useAuth } from "@/context/AuthContext";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Button } from "@/components/ui/button";
import { Card, Mono } from "@/components/Common";
import { StatusBadge } from "@/components/StatusBadge";
import { EmptyRow, Td, Th } from "@/components/TxnFilters";
import { api, errMsg } from "@/lib/api";
import { dt, money } from "@/lib/format";

const EMPTY = { amount: "", beneficiary_name: "", account_no: "", account_confirm: "", ifsc: "", bank_name: "", mobile: "" };

function validate(f) {
  const e = {};
  if (!/^\d+(\.\d{1,2})?$/.test(f.amount) || Number(f.amount) <= 0) e.amount = "Enter a valid amount";
  if (f.beneficiary_name.trim().length < 3) e.beneficiary_name = "Enter the account holder's name";
  if (!/^\d{6,20}$/.test(f.account_no)) e.account_no = "6–20 digits";
  if (f.account_no !== f.account_confirm) e.account_confirm = "Account numbers don't match";
  if (!/^[A-Z]{4}0[A-Z0-9]{6}$/.test(f.ifsc)) e.ifsc = "Format: ABCD0123456";
  if (f.bank_name.trim().length < 2) e.bank_name = "Bank name required";
  if (f.mobile && !/^\+?\d{10,15}$/.test(f.mobile)) e.mobile = "Invalid mobile number";
  return e;
}

export default function Withdraw() {
  const { user } = useAuth();
  const [f, setF] = useState(EMPTY);
  const [errors, setErrors] = useState({});
  const [busy, setBusy] = useState(false);
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const load = () => api.get("/user/withdrawal-requests").then((r) => setItems(r.data.items)).catch((e) => toast.error(errMsg(e))).finally(() => setLoading(false));
  const allowed = user?.signup_source === "self" && user?.approval === "APPROVED";
  useEffect(() => { if (allowed) load(); }, [allowed]);
  if (!allowed) return <Navigate to="/app" replace />;

  const submit = async (e) => {
    e.preventDefault();
    const v = validate(f);
    setErrors(v);
    if (Object.keys(v).length) return;
    setBusy(true);
    try {
      const { account_confirm, ...body } = f;
      await api.post("/user/withdrawal-requests", { ...body, mobile: body.mobile || null });
      toast.success("Withdrawal request submitted");
      setF(EMPTY); load();
    } catch (err) { toast.error(errMsg(err)); } finally { setBusy(false); }
  };
  const fld = (k, label, props = {}) => (
    <div className="space-y-1.5"><Label className="text-xs">{label}</Label>
      <Input data-testid={`withdraw-${k}-input`} value={f[k]} onChange={(e) => setF({ ...f, [k]: props.upper ? e.target.value.toUpperCase() : e.target.value })} {...props.input} />
      {errors[k] && <p className="text-[11px] text-red-700" data-testid={`withdraw-${k}-error`}>{errors[k]}</p>}</div>
  );
  return (
    <div>
      <div className="mb-6 rise">
        <h1 className="text-2xl font-semibold tracking-tight" data-testid="page-title">Withdraw</h1>
        <p className="text-sm text-slate-500 mt-1">Enter the amount and your bank details. It is reviewed and paid out by an administrator.</p>
      </div>
      <Card className="p-5 sm:p-6 mb-8">
        <form onSubmit={submit} noValidate data-testid="withdraw-form" className="grid sm:grid-cols-2 gap-4">
          {fld("amount", "Amount (₹)", { input: { inputMode: "decimal", placeholder: "0.00" } })}
          {fld("beneficiary_name", "Account holder name")}
          {fld("account_no", "Bank account number", { input: { inputMode: "numeric" } })}
          {fld("account_confirm", "Confirm account number", { input: { inputMode: "numeric" } })}
          {fld("ifsc", "IFSC code", { upper: true, input: { maxLength: 11, placeholder: "ABCD0123456" } })}
          {fld("bank_name", "Bank name")}
          {fld("mobile", "Mobile (optional)")}
          <div className="sm:col-span-2"><Button type="submit" disabled={busy} className="bg-[#0353a4] hover:bg-[#02366d]" data-testid="withdraw-submit-button">{busy ? "Submitting…" : "Submit request"}</Button></div>
        </form>
      </Card>
      <h2 className="text-sm font-semibold text-slate-700 mb-3">My withdrawal requests</h2>
      <Card>
        <div className="overflow-x-auto">
          <table className="w-full" data-testid="withdraw-history-table">
            <thead><tr><Th>Reference</Th><Th>Amount</Th><Th>Account</Th><Th>Status</Th><Th>Requested</Th></tr></thead>
            <tbody className="divide-y divide-slate-100">
              {items.length === 0 && <EmptyRow cols={5} loading={loading} text="No withdrawal requests yet" />}
              {items.map((w) => (
                <tr key={w.id} data-testid={`withdraw-row-${w.id}`}>
                  <Td><Mono>{w.reference}</Mono></Td><Td className="font-semibold tnum">{money(w.amount)}</Td>
                  <Td>{w.beneficiary.account_masked} · {w.beneficiary.bank_name}</Td>
                  <Td><StatusBadge status={w.status} />{w.status === "REJECTED" && w.reject_reason ? <div className="text-[11px] text-slate-500 mt-1">{w.reject_reason}</div> : null}</Td>
                  <Td className="text-slate-500">{dt(w.created_at)}</Td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  );
}
