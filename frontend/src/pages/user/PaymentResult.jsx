import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { CheckCircle2, Clock, Loader2, XCircle } from "lucide-react";
import { Button } from "@/components/ui/button";
import { api, errMsg } from "@/lib/api";
import { dt, money } from "@/lib/format";

const FINAL = ["SUCCESS", "FAILED", "EXPIRED", "CANCELLED", "REFUNDED"];

export default function PaymentResult() {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const [id, setId] = useState(params.get("txn"));
  useEffect(() => {
    sessionStorage.removeItem("pending_txn");
    if (!id) api.get("/payments", { params: { page_size: 1 } }).then((r) => (r.data.items[0] ? setId(r.data.items[0].id) : navigate("/app", { replace: true }))).catch(() => navigate("/app", { replace: true }));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const [txn, setTxn] = useState(null);
  const [error, setError] = useState("");
  const tries = useRef(0);
  const [left, setLeft] = useState(5);

  const poll = useCallback(async () => {
    try {
      const { data } = await api.get(`/payments/${id}/status`);
      setTxn(data.transaction);
      setError("");
      return data.transaction.status;
    } catch (e) {
      const gone = [403, 404].includes(e.response?.status);
      if (gone) setError(errMsg(e));
      return gone ? "ERR" : "RETRY";
    }
  }, [id]);

  useEffect(() => {
    if (!id) return undefined;
    let timer;
    const run = async () => {
      const s = await poll();
      tries.current += 1;
      if (!FINAL.includes(s) && s !== "ERR" && tries.current < 300) timer = setTimeout(run, 3000);
    };
    run();
    return () => clearTimeout(timer);
  }, [id, poll]);

  const s = txn?.status;
  const done = FINAL.includes(s);

  useEffect(() => {
    if (!done) return undefined;
    if (left <= 0) { navigate("/app", { replace: true }); return undefined; }
    const t = setTimeout(() => setLeft((n) => n - 1), 1000);
    return () => clearTimeout(t);
  }, [done, left, navigate]);

  const Icon = s === "SUCCESS" ? CheckCircle2 : FINAL.includes(s) ? XCircle : s ? Clock : Loader2;
  const color = s === "SUCCESS" ? "text-emerald-600" : FINAL.includes(s) ? "text-red-600" : "text-[#0353a4]";
  const title = s === "SUCCESS" ? "Payment verified" : FINAL.includes(s) ? `Payment ${s.toLowerCase()}` : "Verifying your payment…";

  return (
    <div className="max-w-md mx-auto bg-white border border-slate-200 rounded-xl p-8 text-center rise" data-testid="payment-result-card">
      <Icon className={`h-14 w-14 mx-auto ${color} ${!s ? "animate-spin" : ""}`} strokeWidth={1.6} />
      <h1 className="mt-4 text-2xl font-semibold" data-testid="payment-result-title">{error ? "Could not load payment" : title}</h1>
      {error && <p className="text-sm text-red-700 mt-2">{error}</p>}
      {txn && (
        <div className="mt-6 text-left rounded-lg bg-slate-50 border border-slate-200 p-4 space-y-2 text-sm">
          <div className="flex justify-between"><span className="text-slate-500">Amount</span><span className="font-semibold tnum">{money(txn.amount)}</span></div>
          <div className="flex justify-between"><span className="text-slate-500">Order ID</span><span className="font-mono text-xs">{txn.order_id}</span></div>
          <div className="flex justify-between"><span className="text-slate-500">Status</span><span className="font-semibold" data-testid="payment-result-status">{txn.status}</span></div>
          {txn.utr && <div className="flex justify-between"><span className="text-slate-500">UTR</span><span className="font-mono text-xs">{txn.utr}</span></div>}
          <div className="flex justify-between"><span className="text-slate-500">Updated</span><span>{dt(txn.updated_at)}</span></div>
        </div>
      )}
      {txn && !done && (
        <>
          <p className="text-xs text-slate-500 mt-4" data-testid="payment-result-waiting-note">Complete the payment on the payment page. Keep this page open: it updates automatically once your payment is confirmed.</p>
          {txn.pay_url && <Button asChild className="mt-4 bg-emerald-600 hover:bg-emerald-700"><a href={txn.pay_url} target="_blank" rel="noopener noreferrer" data-testid="payment-result-open-pay-page">Open payment page</a></Button>}
        </>
      )}
      {done && <p className="text-xs text-slate-500 mt-4" data-testid="payment-result-redirect-note">Returning to home in {left}s…</p>}
      <div className="mt-6 flex gap-2 justify-center">
        <Button asChild variant="outline"><Link to="/app/history" data-testid="result-history-link">View history</Link></Button>
        <Button asChild className="bg-[#0353a4] hover:bg-[#02366d]"><Link to="/app" data-testid="result-new-payment-link">New payment</Link></Button>
      </div>
    </div>
  );
}
