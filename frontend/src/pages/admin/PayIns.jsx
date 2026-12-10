import { useState } from "react";
import { Eye } from "lucide-react";
import { PageHeader } from "@/components/AdminLayout";
import { Card, Mono, Pager } from "@/components/Common";
import { StatusBadge } from "@/components/StatusBadge";
import { TxnDetailSheet } from "@/components/TxnDetailSheet";
import { EmptyRow, FilterBar, PAYIN_STATUSES, Td, Th, useFilters, useGateways, usePaged } from "@/components/TxnFilters";
import { dt, money } from "@/lib/format";

export default function PayIns() {
  const [f, setF, params] = useFilters();
  const [sort, setSort] = useState({ sort: "created_at", order: "desc" });
  const list = usePaged("/payments", { ...params, ...sort });
  const gateways = useGateways();
  const [open, setOpen] = useState(null);
  const sortBy = (k) => setSort((s) => ({ sort: k, order: s.sort === k && s.order === "desc" ? "asc" : "desc" }));
  const SortTh = ({ k, children }) => <Th><button onClick={() => sortBy(k)} className="uppercase hover:text-slate-900" data-testid={`sort-${k}`}>{children}{sort.sort === k ? (sort.order === "desc" ? " ↓" : " ↑") : ""}</button></Th>;
  return (
    <div>
      <PageHeader title="Pay-In Transactions" subtitle="Every UPI collection request, with gateway-verified status." />
      <Card>
        <FilterBar f={f} setF={setF} statuses={PAYIN_STATUSES} gateways={gateways} exportKind="payin" exportParams={params} />
        <div className="overflow-x-auto">
          <table className="w-full" data-testid="payins-table">
            <thead><tr>
              <Th>Transaction ID</Th><SortTh k="order_id">Order ID</SortTh><Th>User ID</Th><SortTh k="username">Username</SortTh><SortTh k="amount">Amount</SortTh>
              <Th>Gateway</Th><Th>Method</Th><SortTh k="status">Status</SortTh><Th>Gateway Ref</Th><SortTh k="created_at">Created</SortTh><SortTh k="updated_at">Updated</SortTh><Th>Actions</Th>
            </tr></thead>
            <tbody className="divide-y divide-slate-100">
              {list.items.length === 0 && <EmptyRow cols={12} loading={list.loading} />}
              {list.items.map((t) => (
                <tr key={t.id} className="hover:bg-slate-50" data-testid={`payin-row-${t.id}`}>
                  <Td><Mono>{t.id.slice(0, 8)}…</Mono></Td>
                  <Td><Mono>{t.order_id}</Mono></Td>
                  <Td><Mono>{t.user_id.slice(0, 8)}…</Mono></Td>
                  <Td className="font-medium">{t.username}</Td>
                  <Td className="font-semibold tnum">{money(t.amount)}</Td>
                  <Td>{t.gateway_name}</Td>
                  <Td>{t.payment_method}</Td>
                  <Td><StatusBadge status={t.status} /></Td>
                  <Td><Mono>{t.gateway_order_no}</Mono></Td>
                  <Td className="text-slate-500">{dt(t.created_at)}</Td>
                  <Td className="text-slate-500">{dt(t.updated_at)}</Td>
                  <Td><button onClick={() => setOpen(t.id)} className="p-1.5 rounded-md text-slate-500 hover:bg-slate-100 hover:text-[#0353a4]" data-testid={`payin-view-${t.id}`}><Eye className="h-4 w-4" /></button></Td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <Pager page={list.page} pageSize={list.pageSize} total={list.total} onPage={list.setPage} />
      </Card>
      <TxnDetailSheet kind="payin" id={open} admin onClose={() => setOpen(null)} onUpdated={list.reload} />
    </div>
  );
}
