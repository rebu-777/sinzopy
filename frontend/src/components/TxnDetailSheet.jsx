import { useCallback, useEffect, useState } from "react";
import { Copy, RefreshCw } from "lucide-react";
import { toast } from "sonner";
import { Sheet, SheetContent, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Button } from "@/components/ui/button";
import { StatusBadge } from "@/components/StatusBadge";
import { api, errMsg } from "@/lib/api";
import { dt, money } from "@/lib/format";

const Row = ({ label, value, mono, copy }) => (
  <div className="flex items-start justify-between gap-4 py-2.5 border-b border-slate-100 last:border-0">
    <span className="text-xs text-slate-500 shrink-0">{label}</span>
    <span className={`text-right text-sm break-all ${mono ? "font-mono text-[12px]" : "font-medium"}`}>
      {value ?? "—"}
      {copy && value && (
        <button className="ml-1.5 align-middle text-slate-400 hover:text-[#0353a4]" onClick={() => { navigator.clipboard.writeText(value); toast.success("Copied"); }}>
          <Copy className="inline h-3 w-3" />
        </button>
      )}
    </span>
  </div>
);

const Timeline = ({ history, admin }) => (
  <ol className="relative border-l border-slate-200 ml-2 space-y-4">
    {history.map((h) => (
      <li key={h.id} className="ml-4">
        <span className="absolute -left-[5px] mt-1.5 h-2.5 w-2.5 rounded-full bg-[#0353a4]" />
        <div className="flex items-center gap-2 flex-wrap">
          <StatusBadge status={h.to_status} testId={`history-${h.to_status.toLowerCase()}`} />
          <span className="text-[11px] uppercase tracking-wider text-slate-400">{h.source.replace(/_/g, " ")}</span>
        </div>
        <div className="text-xs text-slate-500 mt-1">{dt(h.created_at)}{admin && h.gateway_status ? ` · gateway: ${h.gateway_status}` : ""}</div>
        {h.note && <div className="text-xs text-slate-600 mt-0.5">{h.note}</div>}
      </li>
    ))}
  </ol>
);

export const TxnDetailSheet = ({ kind, id, onClose, admin, onUpdated }) => {
  const [data, setData] = useState(null);
  const [checking, setChecking] = useState(false);
  const base = kind === "payout" ? "/admin/payouts" : "/payments";

  const load = useCallback(async () => {
    if (!id) return;
    try {
      const { data } = await api.get(`${base}/${id}`);
      setData(data);
    } catch (e) { toast.error(errMsg(e)); }
  }, [id, base]);

  useEffect(() => { setData(null); load(); }, [load]);

  const check = async () => {
    setChecking(true);
    try {
      const { data: r } = await api.get(`${base}/${id}/status`);
      if (r.check_error) toast.warning(admin ? `Gateway check: ${r.check_error}` : "Status check is delayed. Please try again shortly."); else toast.success("Status verified");
      await load();
      onUpdated?.();
    } catch (e) { toast.error(errMsg(e)); } finally { setChecking(false); }
  };

  const t = data ? (kind === "payout" ? data.payout : data.transaction) : null;
  return (
    <Sheet open={!!id} onOpenChange={(o) => !o && onClose()}>
      <SheetContent className="w-full sm:max-w-md overflow-y-auto" data-testid="txn-detail-sheet">
        <SheetHeader><SheetTitle>{kind === "payout" ? "Payout details" : "Pay-In details"}</SheetTitle></SheetHeader>
        {!t ? <div className="py-10 text-center text-sm text-slate-500">Loading…</div> : (
          <div className="mt-4 space-y-6">
            <div className="rounded-lg bg-slate-50 border border-slate-200 p-4">
              <div className="text-xs text-slate-500">Amount</div>
              <div className="text-3xl font-semibold tnum mt-1" data-testid="detail-amount">{money(t.amount)}</div>
              <div className="mt-2 flex items-center gap-2"><StatusBadge status={t.status} testId="detail-status" />
                {t.amount_mismatch && <span className="text-[11px] text-red-700 font-semibold">AMOUNT MISMATCH ({t.gateway_amount})</span>}</div>
            </div>
            <div>
              <Row label="Transaction ID" value={t.id} mono copy />
              <Row label="Order ID" value={t.order_id} mono copy />
              {kind === "payin" && admin && <Row label="Username" value={t.username} />}
              {kind === "payout" && <>
                <Row label="Beneficiary" value={t.beneficiary_name} />
                <Row label="Account" value={t.account_masked} mono />
                <Row label="IFSC" value={t.ifsc} mono />
                <Row label="Bank" value={t.bank_name} />
                <Row label="Mobile" value={t.mobile} />
                <Row label="Remarks" value={t.remarks} />
                <Row label="Reference" value={t.reference} />
                <Row label="Created by" value={t.created_by_username} />
              </>}
              <Row label="Method" value={t.payment_method || t.payout_method} />
              {admin && <Row label="Gateway" value={t.gateway_name} />}
              {admin && <Row label="Gateway reference" value={t.gateway_order_no} mono copy />}
              {admin && <Row label="Gateway status" value={t.gateway_status} mono />}
              <Row label="UTR" value={t.utr} mono copy />
              {admin && t.merchant_fee && <Row label="Gateway fee" value={money(t.merchant_fee)} />}
              <Row label="Created" value={dt(t.created_at)} />
              <Row label="Updated" value={dt(t.updated_at)} />
              {admin && t.last_check_error && <Row label="Last gateway error" value={t.last_check_error} />}
            </div>
            <div className="flex gap-2">
              <Button onClick={check} disabled={checking} className="flex-1 bg-[#0353a4] hover:bg-[#02366d]" data-testid="detail-check-status-button">
                <RefreshCw className={`h-4 w-4 mr-2 ${checking ? "animate-spin" : ""}`} />{admin ? "Verify status with gateway" : "Check payment status"}
              </Button>
              {kind === "payin" && !admin && t.pay_url && ["INITIATED", "PENDING"].includes(t.status) && (
                <Button variant="outline" onClick={() => { window.location.href = t.pay_url; }} data-testid="detail-resume-payment-button">Open payment page</Button>
              )}
            </div>
            <div>
              <div className="text-xs font-semibold uppercase tracking-wider text-slate-500 mb-3">Status history</div>
              <Timeline history={data.history} admin={admin} />
            </div>
          </div>
        )}
      </SheetContent>
    </Sheet>
  );
};
