import { useCallback, useEffect, useState } from "react";
import { Pencil, Plus, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { PageHeader } from "@/components/AdminLayout";
import { Card } from "@/components/Common";
import { api, errMsg } from "@/lib/api";

const EMPTY = { label: "", game_type: "", order: "" };

function CategoryDialog({ target, onClose, onDone }) {
  const [f, setF] = useState(EMPTY);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    setF(target ? { label: target.label, game_type: target.game_type || "", order: String(target.order ?? "") } : EMPTY);
  }, [target]);
  const submit = async (e) => {
    e.preventDefault();
    const body = { label: f.label.trim(), game_type: f.game_type.trim() || null };
    if (f.order !== "") body.order = Number(f.order);
    setBusy(true);
    try {
      if (target) await api.patch(`/admin/categories/${target.slug}`, body);
      else await api.post("/admin/categories", body);
      toast.success(target ? "Category updated" : "Category created");
      onDone();
    } catch (err) { toast.error(errMsg(err)); } finally { setBusy(false); }
  };
  return (
    <Dialog open={target !== null} onOpenChange={(o) => !o && onClose()}>
      <DialogContent data-testid="category-dialog">
        <DialogHeader>
          <DialogTitle>{target ? "Edit category" : "New category"}</DialogTitle>
          <DialogDescription>Categories group games in the lobby. The game type matches automatically during auto-assign.</DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} className="space-y-4">
          <div className="space-y-1.5"><Label htmlFor="cat-label">Name</Label><Input id="cat-label" value={f.label} onChange={(e) => setF({ ...f, label: e.target.value })} required data-testid="category-label" /></div>
          <div className="space-y-1.5"><Label htmlFor="cat-type">Game type to match (optional)</Label><Input id="cat-type" placeholder="e.g. slot, fish, casino live" value={f.game_type} onChange={(e) => setF({ ...f, game_type: e.target.value })} data-testid="category-type" /></div>
          <div className="space-y-1.5"><Label htmlFor="cat-order">Display order (optional)</Label><Input id="cat-order" inputMode="numeric" value={f.order} onChange={(e) => /^\d*$/.test(e.target.value) && setF({ ...f, order: e.target.value })} data-testid="category-order" /></div>
          <DialogFooter><Button type="submit" disabled={busy} data-testid="category-submit">{busy ? "Saving…" : target ? "Save changes" : "Create category"}</Button></DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

export default function Categories() {
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [editing, setEditing] = useState(null); // null = closed, false = creating, object = editing
  const load = useCallback(() => {
    api.get("/admin/categories").then((r) => setItems(r.data.items)).catch((e) => toast.error(errMsg(e))).finally(() => setLoading(false));
  }, []);
  useEffect(() => { load(); }, [load]);
  const remove = async (c) => {
    if (!window.confirm(`Delete "${c.label}"? Its ${c.count} games become uncategorised (they are not disabled).`)) return;
    try { const { data } = await api.delete(`/admin/categories/${c.slug}`); toast.success(`Deleted. ${data.games_moved} game(s) uncategorised`); load(); } catch (e) { toast.error(errMsg(e)); }
  };
  return (
    <div className="max-w-4xl">
      <PageHeader title="Categories" subtitle="How games are grouped in the lobby and on the admin dashboard.">
        <Button onClick={() => setEditing(false)} data-testid="category-new"><Plus className="h-4 w-4 mr-1.5" />New category</Button>
      </PageHeader>
      <Card>
        <table className="w-full" data-testid="category-table">
          <thead><tr className="border-b border-slate-200 text-left text-xs uppercase tracking-wide text-slate-500">
            <th className="px-4 py-3">Name</th><th className="px-4 py-3">Slug</th><th className="px-4 py-3">Matches type</th><th className="px-4 py-3">Order</th><th className="px-4 py-3">Games</th><th className="px-4 py-3"></th>
          </tr></thead>
          <tbody className="divide-y divide-slate-100">
            {!loading && items.length === 0 && <tr><td colSpan={6} className="px-4 py-10 text-center text-sm text-slate-500">No categories yet.</td></tr>}
            {items.map((c) => (
              <tr key={c.slug} data-testid={`category-row-${c.slug}`}>
                <td className="px-4 py-2.5 font-medium">{c.label}</td>
                <td className="px-4 py-2.5 font-mono text-xs text-slate-500">{c.slug}</td>
                <td className="px-4 py-2.5 text-sm text-slate-600">{c.game_type || "—"}</td>
                <td className="px-4 py-2.5 text-sm">{c.order}</td>
                <td className="px-4 py-2.5 font-mono text-sm">{c.count}</td>
                <td className="px-4 py-2.5 text-right space-x-2">
                  <Button size="sm" variant="outline" onClick={() => setEditing(c)} data-testid={`category-edit-${c.slug}`}><Pencil className="h-3.5 w-3.5" /></Button>
                  <Button size="sm" variant="outline" className="border-red-200 text-red-700 hover:bg-red-50" onClick={() => remove(c)} data-testid={`category-delete-${c.slug}`}><Trash2 className="h-3.5 w-3.5" /></Button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
      {editing !== null && <CategoryDialog target={editing} onClose={() => setEditing(null)} onDone={() => { setEditing(null); load(); }} />}
    </div>
  );
}
