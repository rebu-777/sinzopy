import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Eye } from "lucide-react";
import { PageHeader } from "@/components/AdminLayout";
import { Card, Mono, Pager } from "@/components/Common";
import { StatusBadge } from "@/components/StatusBadge";
import { TxnDetailSheet } from "@/components/TxnDetailSheet";
import { EmptyRow, FilterBar, PAYIN_STATUSES, PAYOUT_STATUSES, Td, Th, useFilters, useGateways, usePaged } from "@/components/TxnFilters";
import { dt, money } from "@/lib/format";

const ALL = [...new Set([...PAYIN_STATUSES, ...PAYOUT_STATUSES])];

export default function AllTransactions() {
  const [sp] = useSearchParams();
  const [f, setF, params] = useFilters({ type: "all", gateway_id: sp.get("gateway_id") || "all" });
  const list = usePaged("/admin/transactions", params);
  const gateways = useGateways();
  const [open, setOpen] = useState(null);
  return (
    <div>
      <PageHeader title="All Transactions" subtitle="Pay-Ins and Payouts in one ledger. Each is an independent record." />
      <Card>
        <FilterBar f={f} setF={setF} statuses={ALL} gateways={gateways} showType exportKind="all" exportParams={params} />
        <div className="overflow-x-auto">
          <table className="w-full" data-testid="all-transactions-table">
            <thead><tr><Th>Type</Th><Th>Order ID</Th><Th>Party</Th><Th>Amount</Th><Th>Gateway</Th><Th>Status</Th><Th>Gateway Ref</Th><Th>UTR</Th><Th>Created</Th><Th>Actions</Th></tr></thead>
            <tbody className="divide-y divide-slate-100">
              {list.items.length === 0 && <EmptyRow cols={10} loading={list.loading} />}
              {list.items.map((t) => (
                <tr key={t.id} className="hover:bg-slate-50" data-testid={`all-row-${t.id}`}>
                  <Td><span className={`text-[11px] font-bold tracking-wider ${t.type === "PAYIN" ? "text-[#0353a4]" : "text-amber-700"}`}>{t.type === "PAYIN" ? "PAY-IN" : "PAYOUT"}</span></Td>
                  <Td><Mono>{t.order_id}</Mono></Td>
                  <Td>{t.type === "PAYIN" ? t.username : <span>{t.beneficiary_name} <Mono className="text-slate-400">{t.account_masked}</Mono></span>}</Td>
                  <Td className="font-semibold tnum">{money(t.amount)}</Td>
                  <Td>{t.gateway_name}</Td>
                  <Td><StatusBadge status={t.status} /></Td>
                  <Td><Mono>{t.gateway_order_no}</Mono></Td>
                  <Td><Mono>{t.utr}</Mono></Td>
                  <Td className="text-slate-500">{dt(t.created_at)}</Td>
                  <Td><button onClick={() => setOpen({ id: t.id, kind: t.type === "PAYIN" ? "payin" : "payout" })} className="p-1.5 rounded-md text-slate-500 hover:bg-slate-100 hover:text-[#0353a4]" data-testid={`all-view-${t.id}`}><Eye className="h-4 w-4" /></button></Td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <Pager page={list.page} pageSize={list.pageSize} total={list.total} onPage={list.setPage} />
      </Card>
      <TxnDetailSheet kind={open?.kind || "payin"} id={open?.id} admin onClose={() => setOpen(null)} onUpdated={list.reload} />
    </div>
  );
}
