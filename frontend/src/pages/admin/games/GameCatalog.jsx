import { useCallback, useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { ChevronLeft, ChevronRight, Search, Star, ToggleLeft, ToggleRight } from "lucide-react";
import { toast } from "sonner";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { PageHeader } from "@/components/AdminLayout";
import { Card } from "@/components/Common";
import { api, errMsg } from "@/lib/api";

const PAGE = 50;

export default function GameCatalog() {
  const [q, setQ] = useState("");
  const [params] = useSearchParams();
  const [provider, setProvider] = useState(params.get("provider") || "");
  const [category, setCategory] = useState("");
  const [enabled, setEnabled] = useState("");
  const [page, setPage] = useState(1);
  const [data, setData] = useState(null);
  const [cats, setCats] = useState([]);
  const [providers, setProviders] = useState([]);
  const [selected, setSelected] = useState(new Set());
  const [busy, setBusy] = useState(false);
  const [assigned, setAssigned] = useState("");

  const load = useCallback(() => {
    const params = { page, page_size: PAGE };
    if (q.trim()) params.q = q.trim();
    if (provider) params.provider = provider;
    if (category) params.category = category;
    if (enabled) params.enabled = enabled;
    api.get("/admin/catalog", { params }).then((r) => setData(r.data)).catch((e) => toast.error(errMsg(e)));
  }, [q, provider, category, enabled, page]);

  useEffect(() => {
    api.get("/admin/categories").then((r) => setCats(r.data.items)).catch(() => {});
    api.get("/admin/catalog-summary").then((r) => setProviders(r.data.providers)).catch(() => {});
  }, []);
  useEffect(() => { const t = setTimeout(load, q ? 300 : 0); return () => clearTimeout(t); }, [load, q]);

  const patch = async (uid, body) => {
    try { await api.patch(`/admin/catalog/${uid}`, body); load(); } catch (e) { toast.error(errMsg(e)); }
  };
  const bulk = async (body) => {
    setBusy(true);
    try {
      const { data: r } = await api.post("/admin/catalog/bulk", { game_uids: [...selected], ...body });
      toast.success(`${r.updated} game(s) updated`);
      setSelected(new Set()); setAssigned(""); load();
    } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  const autoAssign = async () => {
    setBusy(true);
    try { const { data: r } = await api.post("/admin/catalog/auto-assign"); toast.success(`${r.assigned} game(s) categorised`); load(); } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };

  const items = data?.items || [];
  const allOnPage = items.length > 0 && items.every((g) => selected.has(g.game_uid));
  const togglePage = () => {
    const n = new Set(selected);
    items.forEach((g) => allOnPage ? n.delete(g.game_uid) : n.add(g.game_uid));
    setSelected(n);
  };
  const catLabel = useMemo(() => Object.fromEntries(cats.map((c) => [c.slug, c.label])), [cats]);
  const resetPage = (fn) => (...a) => { setPage(1); fn(...a); };

  return (
    <div>
      <PageHeader title="Game Catalog" subtitle="Every game from the provider list. Enable or disable games, assign categories and mark favourites.">
        <Button variant="outline" onClick={autoAssign} disabled={busy} data-testid="catalog-auto-assign">Auto-assign categories</Button>
      </PageHeader>

      <Card className="mb-4 p-3">
        <div className="flex flex-wrap items-center gap-2">
          <div className="relative min-w-[220px] flex-1">
            <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
            <Input className="pl-9" placeholder="Search game or provider" value={q} onChange={(e) => { setPage(1); setQ(e.target.value); }} data-testid="catalog-search" />
          </div>
          <Select value={provider || "all"} onValueChange={resetPage((v) => setProvider(v === "all" ? "" : v))}>
            <SelectTrigger className="w-[190px]" data-testid="catalog-provider"><SelectValue placeholder="Provider" /></SelectTrigger>
            <SelectContent className="max-h-[320px]">
              <SelectItem value="all">All providers</SelectItem>
              {providers.map((p) => <SelectItem key={p.code} value={p.code}>{p.name} ({p.total})</SelectItem>)}
            </SelectContent>
          </Select>
          <Select value={category || "all"} onValueChange={resetPage((v) => setCategory(v === "all" ? "" : v))}>
            <SelectTrigger className="w-[170px]" data-testid="catalog-category"><SelectValue placeholder="Category" /></SelectTrigger>
            <SelectContent>
              <SelectItem value="all">All categories</SelectItem>
              <SelectItem value="__none">Uncategorised</SelectItem>
              {cats.map((c) => <SelectItem key={c.slug} value={c.slug}>{c.label} ({c.count})</SelectItem>)}
            </SelectContent>
          </Select>
          <Select value={enabled || "all"} onValueChange={resetPage((v) => setEnabled(v === "all" ? "" : v))}>
            <SelectTrigger className="w-[140px]" data-testid="catalog-enabled"><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectItem value="all">Any status</SelectItem>
              <SelectItem value="1">Enabled</SelectItem>
              <SelectItem value="0">Disabled</SelectItem>
            </SelectContent>
          </Select>
        </div>
      </Card>

      {selected.size > 0 && (
        <Card className="mb-4 flex flex-wrap items-center gap-2 border-[#7C3AED]/30 bg-[#faf7ff] p-3" data-testid="catalog-bulk-bar">
          <span className="text-sm font-medium">{selected.size} selected</span>
          <Button size="sm" variant="outline" disabled={busy} onClick={() => bulk({ enabled: true })}>Enable</Button>
          <Button size="sm" variant="outline" disabled={busy} onClick={() => bulk({ enabled: false })}>Disable</Button>
          <Select value={assigned} onValueChange={setAssigned}>
            <SelectTrigger className="h-8 w-[170px] bg-white"><SelectValue placeholder="Assign category" /></SelectTrigger>
            <SelectContent>{cats.map((c) => <SelectItem key={c.slug} value={c.slug}>{c.label}</SelectItem>)}</SelectContent>
          </Select>
          <Button size="sm" disabled={busy || !assigned} onClick={() => bulk({ category: assigned })}>Assign</Button>
          <Button size="sm" variant="ghost" onClick={() => setSelected(new Set())}>Clear</Button>
        </Card>
      )}

      <Card>
        <div className="overflow-x-auto">
          <table className="w-full" data-testid="catalog-table">
            <thead>
              <tr className="border-b border-slate-200 text-left text-xs uppercase tracking-wide text-slate-500">
                <th className="w-10 px-4 py-3"><Checkbox checked={allOnPage} onCheckedChange={togglePage} data-testid="catalog-select-page" /></th>
                <th className="px-4 py-3">Game</th>
                <th className="px-4 py-3">Provider</th>
                <th className="px-4 py-3">Type</th>
                <th className="px-4 py-3">Category</th>
                <th className="px-4 py-3">Enabled</th>
                <th className="px-4 py-3">Featured</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {!data && <tr><td colSpan={7} className="px-4 py-10 text-center text-sm text-slate-500">Loading…</td></tr>}
              {data && items.length === 0 && <tr><td colSpan={7} className="px-4 py-10 text-center text-sm text-slate-500">No games match these filters.</td></tr>}
              {items.map((g) => (
                <tr key={g.game_uid} data-testid={`catalog-row-${g.game_uid}`} className={selected.has(g.game_uid) ? "bg-[#faf7ff]" : ""}>
                  <td className="px-4 py-2.5"><Checkbox checked={selected.has(g.game_uid)} onCheckedChange={(v) => { const n = new Set(selected); v ? n.add(g.game_uid) : n.delete(g.game_uid); setSelected(n); }} /></td>
                  <td className="px-4 py-2.5">
                    <div className="flex items-center gap-3">
                      {g.image ? <img src={g.image} alt="" className="h-9 w-9 rounded bg-slate-100 object-cover" /> : <div className="grid h-9 w-9 place-items-center rounded bg-slate-100 text-[10px] text-slate-400">no art</div>}
                      <div className="min-w-0"><div className="truncate text-sm font-medium">{g.game_name}</div><div className="truncate font-mono text-[10px] text-slate-400">{g.game_uid}</div></div>
                    </div>
                  </td>
                  <td className="px-4 py-2.5 text-sm text-slate-600">{g.provider_name}</td>
                  <td className="px-4 py-2.5 text-sm text-slate-600">{g.game_type}</td>
                  <td className="px-4 py-2.5">
                    <Select value={g.category || "none"} onValueChange={(v) => patch(g.game_uid, { category: v === "none" ? "" : v })}>
                      <SelectTrigger className="h-8 w-[140px]"><SelectValue placeholder="Uncategorised" /></SelectTrigger>
                      <SelectContent>
                        <SelectItem value="none">Uncategorised</SelectItem>
                        {cats.map((c) => <SelectItem key={c.slug} value={c.slug}>{c.label}</SelectItem>)}
                      </SelectContent>
                    </Select>
                  </td>
                  <td className="px-4 py-2.5">
                    <button onClick={() => patch(g.game_uid, { enabled: !g.enabled })} className={g.enabled ? "text-emerald-600" : "text-slate-400"} title={g.enabled ? "Disable" : "Enable"} data-testid={`catalog-toggle-${g.game_uid}`}>
                      {g.enabled ? <ToggleRight className="h-6 w-6" /> : <ToggleLeft className="h-6 w-6" />}
                    </button>
                  </td>
                  <td className="px-4 py-2.5">
                    <button onClick={() => patch(g.game_uid, { featured: !g.featured })} className={g.featured ? "text-amber-500" : "text-slate-300 hover:text-slate-500"} title={g.featured ? "Unfeature" : "Feature"}>
                      <Star className="h-5 w-5" fill={g.featured ? "currentColor" : "none"} />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {data && (
          <div className="flex items-center justify-between border-t border-slate-200 px-4 py-3 text-sm text-slate-600">
            <div data-testid="catalog-count">{data.total} games · page {data.page} of {data.pages}</div>
            <div className="flex items-center gap-2">
              <Button size="sm" variant="outline" disabled={page <= 1} onClick={() => setPage(page - 1)}><ChevronLeft className="h-4 w-4" /></Button>
              <Button size="sm" variant="outline" disabled={page >= data.pages} onClick={() => setPage(page + 1)}><ChevronRight className="h-4 w-4" /></Button>
            </div>
          </div>
        )}
      </Card>
    </div>
  );
}
