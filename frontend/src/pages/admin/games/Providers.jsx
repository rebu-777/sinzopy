import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Search, ToggleLeft, ToggleRight } from "lucide-react";
import { toast } from "sonner";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import { PageHeader } from "@/components/AdminLayout";
import { Card } from "@/components/Common";
import { api, errMsg } from "@/lib/api";

export default function Providers() {
  const [items, setItems] = useState([]);
  const [q, setQ] = useState("");
  const [loading, setLoading] = useState(true);
  const load = useCallback(() => {
    api.get("/admin/catalog-summary").then((r) => setItems(r.data.providers)).catch((e) => toast.error(errMsg(e))).finally(() => setLoading(false));
  }, []);
  useEffect(() => { load(); }, [load]);
  const toggle = async (p, enabled) => {
    try {
      const { data } = await api.post("/admin/catalog/bulk", { provider: p.code, enabled });
      toast.success(`${p.name}: ${data.updated} game(s) ${enabled ? "enabled" : "disabled"}`);
      load();
    } catch (e) { toast.error(errMsg(e)); }
  };
  const rows = items.filter((p) => (p.name + " " + p.code).toLowerCase().includes(q.trim().toLowerCase()));
  return (
    <div>
      <PageHeader title="Providers & Studios" subtitle="Enable or disable every game from a provider at once. Use the catalog to disable single games." />
      <Card>
        <div className="relative border-b border-slate-200 p-3">
          <Search className="absolute left-6 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
          <Input className="pl-9" placeholder="Search provider" value={q} onChange={(e) => setQ(e.target.value)} data-testid="provider-search" />
        </div>
        <div className="overflow-x-auto">
          <table className="w-full" data-testid="provider-table">
            <thead><tr className="border-b border-slate-200 text-left text-xs uppercase tracking-wide text-slate-500">
              <th className="px-4 py-3">Provider</th><th className="px-4 py-3">Code</th><th className="px-4 py-3">Games</th><th className="px-4 py-3">Enabled</th><th className="px-4 py-3"></th>
            </tr></thead>
            <tbody className="divide-y divide-slate-100">
              {loading && <tr><td colSpan={5} className="px-4 py-10 text-center text-sm text-slate-500">Loading…</td></tr>}
              {!loading && rows.length === 0 && <tr><td colSpan={5} className="px-4 py-10 text-center text-sm text-slate-500">No providers match.</td></tr>}
              {rows.map((p) => {
                const allOn = p.enabled === p.total;
                return (
                  <tr key={p.code} data-testid={`provider-row-${p.code}`}>
                    <td className="px-4 py-2.5 font-medium">{p.name}</td>
                    <td className="px-4 py-2.5 font-mono text-xs text-slate-500">{p.code}</td>
                    <td className="px-4 py-2.5 text-sm">{p.total}</td>
                    <td className="px-4 py-2.5 text-sm"><span className={allOn ? "text-emerald-700" : p.enabled ? "text-amber-700" : "text-slate-500"}>{p.enabled}/{p.total}</span></td>
                    <td className="px-4 py-2.5 text-right space-x-2">
                      <Button size="sm" variant="outline" onClick={() => toggle(p, true)} disabled={allOn} data-testid={`provider-enable-${p.code}`}><ToggleRight className="h-3.5 w-3.5 mr-1" />Enable all</Button>
                      <Button size="sm" variant="outline" onClick={() => toggle(p, false)} disabled={p.enabled === 0} data-testid={`provider-disable-${p.code}`}><ToggleLeft className="h-3.5 w-3.5 mr-1" />Disable all</Button>
                      <Button size="sm" variant="ghost" asChild><Link to={`/admin/games/catalog?provider=${encodeURIComponent(p.code)}`}>View</Link></Button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  );
}
