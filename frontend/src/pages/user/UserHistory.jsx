import { useState } from "react";
import { Card, Mono, Pager } from "@/components/Common";
import { StatusBadge } from "@/components/StatusBadge";
import { TxnDetailSheet } from "@/components/TxnDetailSheet";
import { EmptyRow, FilterBar, PAYIN_STATUSES, Td, Th, useFilters, usePaged } from "@/components/TxnFilters";
import { dt, money } from "@/lib/format";

export default function UserHistory() {
  const [f, setF, params] = useFilters();
  const list = usePaged("/payments", params);
  const [open, setOpen] = useState(null);
  return (
    <div>
      <div className="mb-6 rise">
        <h1 className="text-2xl font-semibold tracking-tight" data-testid="page-title">My Pay-In history</h1>
        <p className="text-sm text-slate-500 mt-1">Every payment request you've generated, with its verified status.</p>
      </div>
      <Card>
        <FilterBar f={f} setF={setF} statuses={PAYIN_STATUSES} placeholder="Search order ID or UTR…" />
        <div className="overflow-x-auto">
          <table className="w-full" data-testid="user-history-table">
            <thead><tr><Th>Order ID</Th><Th>Amount</Th><Th>Method</Th><Th>Status</Th><Th>UTR</Th><Th>Created</Th></tr></thead>
            <tbody className="divide-y divide-slate-100">
              {list.items.length === 0 && <EmptyRow cols={6} loading={list.loading} />}
              {list.items.map((t) => (
                <tr key={t.id} onClick={() => setOpen(t.id)} className="hover:bg-slate-50 cursor-pointer" data-testid={`user-txn-row-${t.id}`}>
                  <Td><Mono>{t.order_id}</Mono></Td>
                  <Td className="font-semibold tnum">{money(t.amount)}</Td>
                  <Td>{t.payment_method}</Td>
                  <Td><StatusBadge status={t.status} /></Td>
                  <Td><Mono>{t.utr}</Mono></Td>
                  <Td className="text-slate-500">{dt(t.created_at)}</Td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <Pager page={list.page} pageSize={list.pageSize} total={list.total} onPage={list.setPage} />
      </Card>
      <TxnDetailSheet kind="payin" id={open} onClose={() => setOpen(null)} onUpdated={list.reload} />
    </div>
  );
}
