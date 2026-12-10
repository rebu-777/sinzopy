import { useCallback, useEffect, useState } from "react";
import { Download, Search } from "lucide-react";
import { toast } from "sonner";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { DateRangeFilter } from "@/components/Common";
import { api, downloadExport, errMsg } from "@/lib/api";
import { rangeParams } from "@/lib/format";

export function usePaged(url, filters, pageSize = 20) {
  const [page, setPage] = useState(1);
  const [data, setData] = useState({ items: [], total: 0 });
  const [loading, setLoading] = useState(true);
  const key = JSON.stringify(filters);
  const load = useCallback(async () => {
    setLoading(true);
    try {
      const { data } = await api.get(url, { params: { ...JSON.parse(key), page, page_size: pageSize } });
      setData(data);
    } catch (e) { toast.error(errMsg(e)); } finally { setLoading(false); }
  }, [url, key, page, pageSize]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => { setPage(1); }, [key]);
  return { ...data, page, setPage, pageSize, loading, reload: load };
}

export function useFilters(initial = {}) {
  const [f, setF] = useState({ q: "", status: "all", gateway_id: "all", range: "all", custom: {}, ...initial });
  const [debouncedQ, setDebouncedQ] = useState(f.q);
  useEffect(() => { const t = setTimeout(() => setDebouncedQ(f.q), 350); return () => clearTimeout(t); }, [f.q]);
  const params = {
    ...(debouncedQ ? { q: debouncedQ } : {}),
    ...(f.status !== "all" ? { status: f.status } : {}),
    ...(f.gateway_id !== "all" ? { gateway_id: f.gateway_id } : {}),
    ...(f.type && f.type !== "all" ? { type: f.type } : {}),
    ...rangeParams(f.range, f.custom),
  };
  return [f, setF, params];
}

export function useGateways() {
  const [gws, setGws] = useState([]);
  useEffect(() => { api.get("/admin/gateways").then((r) => setGws(r.data)).catch(() => {}); }, []);
  return gws;
}

export const FilterBar = ({ f, setF, statuses, gateways, exportKind, exportParams, showType, placeholder }) => {
  const doExport = async (fmt) => {
    try {
      const { type, ...rest } = exportParams;
      await downloadExport({ ...rest, kind: exportKind === "all" && type ? type.toLowerCase() : exportKind, fmt });
      toast.success("Export downloaded");
    } catch (e) { toast.error(errMsg(e)); }
  };
  return (
    <div className="flex flex-col xl:flex-row gap-2 p-4 border-b border-slate-200">
      <div className="relative flex-1 min-w-[220px]">
        <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-slate-400" />
        <Input data-testid="filter-search-input" value={f.q} onChange={(e) => setF({ ...f, q: e.target.value })}
          placeholder={placeholder || "Search transaction ID, order ID, username, UTR…"} className="pl-9 h-[38px]" />
      </div>
      <div className="flex flex-wrap gap-2">
        {showType && (
          <Select value={f.type || "all"} onValueChange={(v) => setF({ ...f, type: v })}>
            <SelectTrigger className="w-[130px] h-[38px]" data-testid="filter-type-select"><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectItem value="all">All types</SelectItem><SelectItem value="PAYIN">Pay-In</SelectItem><SelectItem value="PAYOUT">Payout</SelectItem>
            </SelectContent>
          </Select>
        )}
        <Select value={f.status} onValueChange={(v) => setF({ ...f, status: v })}>
          <SelectTrigger className="w-[150px] h-[38px]" data-testid="filter-status-select"><SelectValue /></SelectTrigger>
          <SelectContent>
            <SelectItem value="all">All statuses</SelectItem>
            {statuses.map((s) => <SelectItem key={s} value={s} data-testid={`filter-status-option-${s.toLowerCase()}`}>{s}</SelectItem>)}
          </SelectContent>
        </Select>
        {gateways && (
          <Select value={f.gateway_id} onValueChange={(v) => setF({ ...f, gateway_id: v })}>
            <SelectTrigger className="w-[150px] h-[38px]" data-testid="filter-gateway-select"><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectItem value="all">All gateways</SelectItem>
              {gateways.map((g) => <SelectItem key={g.id} value={g.id}>{g.name}</SelectItem>)}
            </SelectContent>
          </Select>
        )}
        <DateRangeFilter value={f.range} custom={f.custom} onChange={(range, custom) => setF({ ...f, range, custom })} testId="filter-date" />
        {exportKind && (
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button variant="outline" className="h-[38px]" data-testid="export-menu-button"><Download className="h-4 w-4 mr-2" />Export</Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              <DropdownMenuItem onClick={() => doExport("csv")} data-testid="export-csv">Export CSV</DropdownMenuItem>
              <DropdownMenuItem onClick={() => doExport("xlsx")} data-testid="export-xlsx">Export Excel (.xlsx)</DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        )}
      </div>
    </div>
  );
};

export const PAYIN_STATUSES = ["CREATED", "INITIATED", "PENDING", "SUCCESS", "FAILED", "EXPIRED", "CANCELLED", "REFUNDED"];
export const PAYOUT_STATUSES = ["CREATED", "INITIATED", "PROCESSING", "SUCCESS", "FAILED", "REVERSED", "CANCELLED"];

export const Th = ({ children, className = "" }) => (
  <th className={`h-10 px-4 text-left text-[11px] font-semibold uppercase tracking-wider text-slate-500 bg-slate-50 whitespace-nowrap ${className}`}>{children}</th>
);
export const Td = ({ children, className = "" }) => <td className={`px-4 py-3 text-sm whitespace-nowrap ${className}`}>{children}</td>;

export const EmptyRow = ({ cols, loading, text = "No transactions match these filters" }) => (
  <tr><td colSpan={cols} className="px-4 py-14 text-center text-sm text-slate-500" data-testid="table-empty">{loading ? "Loading…" : text}</td></tr>
);
