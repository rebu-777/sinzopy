import { useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { ArrowRight, Loader2, Minus, Plus, ShieldCheck } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { StatusBadge } from "@/components/StatusBadge";
import { TxnDetailSheet } from "@/components/TxnDetailSheet";
import { api, errMsg, newIdempotencyKey } from "@/lib/api";
import { dt, money } from "@/lib/format";
import { useAuth } from "@/context/AuthContext";

const AMOUNT_RE = /^\d{0,9}(\.\d{0,2})?$/;

function AmountCard({ config, gateway, onCreated }) {
  const [value, setValue] = useState("0.00");
  const [busy, setBusy] = useState(false);
  const idem = useRef(null);
  const navigate = useNavigate();
  const min = Number(config?.payin_min || 1), max = Number(config?.payin_max || 100000), step = Number(config?.payin_step || 100);
  const num = Number(value || 0);
  const error = value === "" || num === 0 ? "" : num < min ? `Minimum amount is ${money(min)}` : num > max ? `Maximum amount is ${money(max)}` : "";
  const valid = num > 0 && !error;

  const set = (n) => { idem.current = null; setValue(Math.min(Math.max(0, Math.round(n * 100) / 100), max).toFixed(2)); };
  const onType = (e) => {
    const v = e.target.value.replace(/[^\d.]/g, "");
    if (AMOUNT_RE.test(v)) { idem.current = null; setValue(v); }
  };

  const generate = async () => {
    if (!valid || busy) return;
    if (!idem.current) idem.current = newIdempotencyKey();
    setBusy(true);
    try {
      const { data } = await api.post("/payments/create", { amount: num.toFixed(2), gateway_id: gateway.id }, { headers: { "Idempotency-Key": idem.current } });
      if (data.pay_url) {
        sessionStorage.setItem("pending_txn", data.transaction.id);
        window.location.href = data.pay_url;
        return;
      }
      onCreated?.();
    } catch (e) {
      idem.current = null;
      toast.error(errMsg(e));
      onCreated?.();
    } finally { setBusy(false); }
  };

  return (
    <div className="w-full max-w-[520px] mx-auto bg-white border border-slate-200 rounded-xl p-6 sm:p-10 rise" data-testid={`amount-card-${gateway.id}`}>
      <div className="text-center">
        <div className="inline-block mb-4 rounded-full bg-[#0353a4]/10 text-[#0353a4] text-xs font-semibold px-3 py-1" data-testid={`gateway-label-${gateway.id}`}>{gateway.name}</div>
        <div className="text-[11px] font-semibold uppercase tracking-[0.2em] text-slate-400">Enter amount</div>
        <div className="mt-3 text-5xl sm:text-6xl font-bold tracking-tight tnum text-slate-900" data-testid={`amount-display-${gateway.id}`}>
          <span className="text-slate-300 mr-1">₹</span>{Number(value || 0).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
        </div>
      </div>
      <div className="mt-8 flex items-center gap-3">
        <button type="button" data-testid={`amount-decrement-button-${gateway.id}`} onClick={() => set(num - step)} disabled={num <= 0}
          className="h-14 w-14 shrink-0 rounded-full border border-slate-200 grid place-items-center text-slate-700 hover:bg-slate-50 hover:border-[#0353a4] active:scale-95 transition-[transform,background-color,border-color] disabled:opacity-40">
          <Minus className="h-5 w-5" />
        </button>
        <div className="relative flex-1">
          <span className="absolute left-4 top-1/2 -translate-y-1/2 text-lg font-semibold text-slate-400">₹</span>
          <input data-testid={`amount-input-${gateway.id}`} inputMode="decimal" value={value} onChange={onType} onFocus={(e) => e.target.select()}
            onBlur={() => setValue(Number(value || 0).toFixed(2))}
            className={`w-full h-14 rounded-lg border bg-slate-50 pl-9 pr-4 text-center text-xl font-semibold tnum outline-none transition-colors focus:bg-white focus:border-[#0353a4] focus:ring-4 focus:ring-[#0353a4]/10 ${error ? "border-red-300" : "border-slate-200"}`} />
        </div>
        <button type="button" data-testid={`amount-increment-button-${gateway.id}`} onClick={() => set(num + step)} disabled={num >= max}
          className="h-14 w-14 shrink-0 rounded-full border border-slate-200 grid place-items-center text-slate-700 hover:bg-slate-50 hover:border-[#0353a4] active:scale-95 transition-[transform,background-color,border-color] disabled:opacity-40">
          <Plus className="h-5 w-5" />
        </button>
      </div>
      <div className="h-6 mt-2 text-center text-xs">
        {error ? <span className="text-red-700" data-testid={`amount-error-${gateway.id}`}>{error}</span> : <span className="text-slate-400">Limits: {money(min)} – {money(max)}</span>}
      </div>
      <Button data-testid={`generate-payment-button-${gateway.id}`} onClick={generate} disabled={!valid || busy}
        className="mt-4 w-full h-14 text-base font-bold tracking-[0.12em] bg-[#0353a4] hover:bg-[#02366d] rounded-lg">
        {busy ? <><Loader2 className="h-5 w-5 mr-2 animate-spin" />CREATING ORDER…</> : "GENERATE PAYMENT"}
      </Button>
      <div className="mt-5 flex items-center justify-center gap-1.5 text-xs text-slate-500">
        <ShieldCheck className="h-3.5 w-3.5 text-emerald-600" />You'll complete this on a secure UPI page
      </div>
    </div>
  );
}

export default function UserHome() {
  const { user } = useAuth();
  const [config, setConfig] = useState(null);
  const [recent, setRecent] = useState([]);
  const [open, setOpen] = useState(null);
  const navigate = useNavigate();
  useEffect(() => {
    const back = () => {
      const id = sessionStorage.getItem("pending_txn");
      if (id) navigate(`/payment/result?txn=${id}`);
    };
    back();
    window.addEventListener("pageshow", back);
    return () => window.removeEventListener("pageshow", back);
  }, [navigate]);
  const loadRecent = () => api.get("/payments", { params: { page_size: 5 } }).then((r) => setRecent(r.data.items)).catch(() => {});
  const approved = user?.approval === "APPROVED";
  useEffect(() => {
    if (!approved) return;
    api.get("/payments/config").then((r) => setConfig(r.data)).catch((e) => toast.error(errMsg(e)));
    loadRecent();
  }, [approved]);

  if (!approved) {
    return (
      <div className="max-w-[520px] mx-auto bg-white border border-slate-200 rounded-xl p-8 text-center rise" data-testid="account-not-approved">
        <h1 className="text-xl font-semibold">{user?.approval === "PENDING_APPROVAL" ? "Waiting for approval" : "Access restricted"}</h1>
        <p className="text-sm text-slate-500 mt-2">Deposits and withdrawals become available once an administrator approves your account.</p>
      </div>
    );
  }

  return (
    <div>
      <div className="text-center mb-8 rise">
        <h1 className="text-2xl sm:text-3xl font-semibold tracking-tight">Hello, {user?.full_name?.split(" ")[0]}</h1>
        <p className="text-sm text-slate-500 mt-1">Add funds with a UPI payment in one tap.</p>
      </div>
      {config && config.gateways.length === 0 && (
        <div className="max-w-[520px] mx-auto bg-white border border-slate-200 rounded-xl p-8 text-center text-sm text-slate-500" data-testid="no-gateway-message">Deposits are temporarily unavailable. Please try again later.</div>
      )}
      <div className={`mx-auto grid gap-6 ${config?.gateways.length > 1 ? "max-w-[1080px] lg:grid-cols-2" : "max-w-[520px]"}`} data-testid="gateway-cards">
        {config?.gateways.map((g) => <AmountCard key={g.id} config={config} gateway={g} onCreated={loadRecent} />)}
      </div>
      <div className="max-w-[520px] mx-auto mt-10">
        <div className="flex items-center justify-between mb-3">
          <h2 className="text-sm font-semibold text-slate-700">Recent deposits</h2>
          <Link to="/app/history" className="text-sm text-[#0353a4] hover:underline flex items-center gap-1" data-testid="view-all-history-link">View all <ArrowRight className="h-3.5 w-3.5" /></Link>
        </div>
        <div className="bg-white border border-slate-200 rounded-lg divide-y divide-slate-100" data-testid="recent-payments-list">
          {recent.length === 0 && <div className="py-8 text-center text-sm text-slate-500">No payments yet</div>}
          {recent.map((t) => (
            <button key={t.id} onClick={() => setOpen(t.id)} data-testid={`recent-payment-${t.id}`} className="w-full flex items-center justify-between px-4 py-3 hover:bg-slate-50 text-left transition-colors">
              <div>
                <div className="font-semibold tnum">{money(t.amount)}</div>
                <div className="text-xs text-slate-500 font-mono">{t.order_id} · {dt(t.created_at)}</div>
              </div>
              <StatusBadge status={t.status} testId={`recent-status-${t.id}`} />
            </button>
          ))}
        </div>
      </div>
      <TxnDetailSheet kind="payin" id={open} onClose={() => setOpen(null)} onUpdated={loadRecent} />
    </div>
  );
}
