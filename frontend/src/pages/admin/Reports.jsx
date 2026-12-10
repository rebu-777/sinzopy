import { useEffect, useState } from "react";
import { Download } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { PageHeader } from "@/components/AdminLayout";
import { Card, DateRangeFilter, Mono } from "@/components/Common";
import { StatusBadge } from "@/components/StatusBadge";
import { EmptyRow, Td, Th } from "@/components/TxnFilters";
import { api, downloadExport, errMsg } from "@/lib/api";
import { money, rangeParams } from "@/lib/format";

const ReportTable = ({ title, rows, group, testId }) => (
  <Card className="overflow-hidden" data-testid={testId}>
    <div className="px-4 py-3 border-b border-slate-200 font-semibold text-sm">{title}</div>
    <div className="overflow-x-auto">
      <table className="w-full">
        <thead><tr>
          <Th>{group === "gateway" ? "Gateway" : "User"}</Th><Th>Total</Th><Th>Successful</Th><Th>Failed</Th><Th>Pending</Th><Th>Total amount</Th><Th>Success amount</Th><Th>Success rate</Th>
        </tr></thead>
        <tbody className="divide-y divide-slate-100">
          {rows.length === 0 && <EmptyRow cols={8} text="No transactions in this period" />}
          {rows.map((r) => (
            <tr key={r.key || "none"} data-testid={`report-row-${r.key}`}>
              <Td className="font-medium">{group === "gateway" ? r.key : <span>{r.full_name || r.username} <Mono className="text-slate-400">@{r.username}</Mono> {r.user_status && <StatusBadge status={r.user_status} />}</span>}</Td>
              <Td className="tnum">{r.count}</Td><Td className="tnum text-emerald-700">{r.success}</Td><Td className="tnum text-red-700">{r.failed}</Td><Td className="tnum">{r.pending}</Td>
              <Td className="tnum">{money(r.amount)}</Td><Td className="tnum font-semibold">{money(r.success_amount)}</Td>
              <Td><div className="flex items-center gap-2"><div className="h-1.5 w-16 bg-slate-100 rounded-full overflow-hidden"><div className="h-full bg-emerald-500" style={{ width: `${r.success_rate}%` }} /></div><span className="text-xs tnum">{r.success_rate}%</span></div></Td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  </Card>
);

export default function Reports() {
  const [group, setGroup] = useState("gateway");
  const [range, setRange] = useState("30d");
  const [custom, setCustom] = useState({});
  const [data, setData] = useState(null);
  useEffect(() => {
    api.get("/admin/reports", { params: { group, ...rangeParams(range, custom) } }).then((r) => setData(r.data)).catch((e) => toast.error(errMsg(e)));
  }, [group, range, custom]);
  const exp = async (fmt) => {
    try { await downloadExport({ kind: "all", fmt, ...rangeParams(range, custom) }); toast.success("Export downloaded"); } catch (e) { toast.error(errMsg(e)); }
  };
  return (
    <div>
      <PageHeader title="Reports" subtitle="Gateway-wise and user-wise performance for any date range.">
        <DateRangeFilter value={range} custom={custom} onChange={(v, c) => { setRange(v); setCustom(c || {}); }} testId="reports-range" />
        <Button variant="outline" onClick={() => exp("csv")} data-testid="reports-export-csv"><Download className="h-4 w-4 mr-1.5" />CSV</Button>
        <Button variant="outline" onClick={() => exp("xlsx")} data-testid="reports-export-xlsx"><Download className="h-4 w-4 mr-1.5" />Excel</Button>
      </PageHeader>
      <Tabs value={group} onValueChange={setGroup} className="mb-4">
        <TabsList><TabsTrigger value="gateway" data-testid="reports-tab-gateway">Gateway-wise</TabsTrigger><TabsTrigger value="user" data-testid="reports-tab-user">User-wise</TabsTrigger></TabsList>
      </Tabs>
      {data && data.group === group && (
        <div className="space-y-5">
          <ReportTable title="Pay-In" rows={data.payin} group={group} testId="report-payin" />
          {group === "gateway" && <ReportTable title="Payout" rows={data.payout} group={group} testId="report-payout" />}
        </div>
      )}
    </div>
  );
}
