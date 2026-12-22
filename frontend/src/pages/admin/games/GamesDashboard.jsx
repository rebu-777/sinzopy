import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ImageOff, Library, PlayCircle, RefreshCw, Star, Tags, ToggleLeft } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { PageHeader } from "@/components/AdminLayout";
import { Card } from "@/components/Common";
import { api, errMsg } from "@/lib/api";

const Stat = ({ icon: Icon, label, value, hint, testId }) => (
  <Card className="p-5" data-testid={testId}>
    <div className="flex items-center gap-2 text-xs font-medium uppercase tracking-wide text-slate-500"><Icon className="h-4 w-4" />{label}</div>
    <div className="mt-3 text-3xl font-semibold tracking-tight">{value ?? "—"}</div>
    {hint && <div className="mt-1 text-xs text-slate-500">{hint}</div>}
  </Card>
);

const Bar = ({ label, count, max, sub }) => (
  <div className="flex items-center gap-3 py-1.5 text-sm">
    <div className="w-40 truncate" title={label}>{label}</div>
    <div className="h-2 flex-1 rounded-full bg-slate-100"><div className="h-2 rounded-full bg-[#7C3AED]" style={{ width: `${Math.max(2, (count / max) * 100)}%` }} /></div>
    <div className="w-20 text-right font-mono text-xs text-slate-600">{count}{sub && <span className="text-slate-400">/{sub}</span>}</div>
  </div>
);

export default function GamesDashboard() {
  const [s, setS] = useState(null);
  const load = useCallback(() => {
    api.get("/admin/catalog-summary").then((r) => setS(r.data)).catch((e) => toast.error(errMsg(e)));
  }, []);
  useEffect(() => { load(); }, [load]);
  const sync = async () => {
    try { const { data } = await api.post("/admin/catalog/sync-images"); toast.success(`Icons matched: ${data.matched}`); load(); } catch (e) { toast.error(errMsg(e)); }
  };
  return (
    <div>
      <PageHeader title="Games Dashboard" subtitle="Everything about the games section in one place: catalog size, availability and where to manage each part.">
        <Button variant="outline" onClick={sync} data-testid="games-sync-icons"><RefreshCw className="h-4 w-4 mr-1.5" />Sync icons</Button>
        <Button asChild className="bg-[#7C3AED] hover:bg-[#6D28D9]"><Link to="/admin/games/catalog"><Library className="h-4 w-4 mr-1.5" />Open catalog</Link></Button>
      </PageHeader>
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Stat icon={Library} label="Games in catalog" value={s?.total} hint={`${s?.providers?.length || 0} providers`} testId="games-stat-total" />
        <Stat icon={ToggleLeft} label="Enabled" value={s?.enabled} hint={s ? `${s.disabled} disabled` : ""} testId="games-stat-enabled" />
        <Stat icon={ImageOff} label="With icon" value={s?.with_image} hint={s ? `${s.total - s.with_image} missing art` : ""} testId="games-stat-images" />
        <Stat icon={Star} label="Featured" value={s?.featured} hint="Shown first on the home page" testId="games-stat-featured" />
      </div>
      <div className="mt-6 grid gap-6 lg:grid-cols-2">
        <Card className="p-5" data-testid="games-top-providers">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="text-sm font-semibold">Top providers</h2>
            <Link to="/admin/games/providers" className="text-xs text-[#7C3AED] hover:underline">Manage providers</Link>
          </div>
          {(s?.providers || []).slice(0, 12).map((p) => <Bar key={p.code} label={p.name} count={p.enabled} sub={p.total} max={s.providers[0]?.total || 1} />)}
          {!s && <div className="py-8 text-center text-sm text-slate-500">Loading…</div>}
        </Card>
        <div className="space-y-6">
          <Card className="p-5" data-testid="games-categories">
            <div className="mb-3 flex items-center justify-between">
              <h2 className="text-sm font-semibold flex items-center gap-2"><Tags className="h-4 w-4" />Categories</h2>
              <Link to="/admin/games/categories" className="text-xs text-[#7C3AED] hover:underline">Manage</Link>
            </div>
            {(s?.categories || []).map((c) => <Bar key={c.slug} label={c.label} count={c.count} max={Math.max(1, ...s.categories.map((x) => x.count))} />)}
            {s?.categories?.length === 0 && <div className="py-6 text-center text-sm text-slate-500">No categories yet</div>}
          </Card>
          <Card className="p-5" data-testid="games-types">
            <h2 className="mb-3 text-sm font-semibold flex items-center gap-2"><PlayCircle className="h-4 w-4" />Game types</h2>
            {(s?.types || []).slice(0, 8).map((t) => <Bar key={t.type} label={t.type} count={t.count} max={s.types[0]?.count || 1} />)}
          </Card>
        </div>
      </div>
    </div>
  );
}
