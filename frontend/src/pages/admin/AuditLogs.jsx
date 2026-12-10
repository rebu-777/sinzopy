import { useEffect, useState } from "react";
import { Search } from "lucide-react";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { PageHeader } from "@/components/AdminLayout";
import { Card, DateRangeFilter, Mono, Pager } from "@/components/Common";
import { EmptyRow, Td, Th, usePaged } from "@/components/TxnFilters";
import { dt, rangeParams } from "@/lib/format";

const GROUPS = [["all", "All actions"], ["auth", "Authentication"], ["user", "Users"], ["gateway", "Gateways"], ["payout", "Payouts"], ["payin", "Pay-Ins"], ["settings", "Settings"], ["report", "Exports"], ["beneficiary", "Beneficiaries"]];

export default function AuditLogs() {
  const [q, setQ] = useState("");
  const [dq, setDq] = useState("");
  const [action, setAction] = useState("all");
  const [range, setRange] = useState("all");
  const [custom, setCustom] = useState({});
  useEffect(() => { const t = setTimeout(() => setDq(q), 350); return () => clearTimeout(t); }, [q]);
  const list = usePaged("/admin/audit-logs", { ...(dq ? { q: dq } : {}), ...(action !== "all" ? { action: `${action}.` } : {}), ...rangeParams(range, custom) }, 30);
  return (
    <div>
      <PageHeader title="Audit Logs" subtitle="Immutable record of every administrative and security-relevant action." />
      <Card>
        <div className="flex flex-col lg:flex-row gap-2 p-4 border-b border-slate-200">
          <div className="relative flex-1"><Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-slate-400" />
            <Input data-testid="audit-search-input" className="pl-9 h-[38px]" placeholder="Search actor, action or target…" value={q} onChange={(e) => setQ(e.target.value)} /></div>
          <Select value={action} onValueChange={setAction}>
            <SelectTrigger className="w-[180px] h-[38px]" data-testid="audit-action-filter"><SelectValue /></SelectTrigger>
            <SelectContent>{GROUPS.map(([k, l]) => <SelectItem key={k} value={k}>{l}</SelectItem>)}</SelectContent>
          </Select>
          <DateRangeFilter value={range} custom={custom} onChange={(v, c) => { setRange(v); setCustom(c || {}); }} testId="audit-range" />
        </div>
        <div className="overflow-x-auto">
          <table className="w-full" data-testid="audit-table">
            <thead><tr><Th>Time</Th><Th>Actor</Th><Th>Action</Th><Th>Target</Th><Th>Details</Th><Th>IP</Th></tr></thead>
            <tbody className="divide-y divide-slate-100">
              {list.items.length === 0 && <EmptyRow cols={6} loading={list.loading} text="No audit entries" />}
              {list.items.map((a) => (
                <tr key={a.id} data-testid={`audit-row-${a.id}`}>
                  <Td className="text-slate-500">{dt(a.created_at)}</Td>
                  <Td className="font-medium">{a.actor_username}<span className="ml-1.5 text-[10px] uppercase text-slate-400">{a.actor_role}</span></Td>
                  <Td><span className="rounded bg-slate-100 px-2 py-0.5 font-mono text-[11px]">{a.action}</span></Td>
                  <Td><span className="text-xs text-slate-500">{a.target_type}</span> <Mono>{a.target_id?.slice(0, 12)}</Mono></Td>
                  <Td className="max-w-[380px] whitespace-normal"><code className="text-[11px] text-slate-600 break-all">{Object.keys(a.details || {}).length ? JSON.stringify(a.details) : "—"}</code></Td>
                  <Td><Mono>{a.ip}</Mono></Td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <Pager page={list.page} pageSize={list.pageSize} total={list.total} onPage={list.setPage} />
      </Card>
    </div>
  );
}
