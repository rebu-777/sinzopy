import { useEffect, useMemo, useState } from "react";
import { ArrowDown, ArrowUp, Plus, Search, X } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { PageHeader } from "@/components/AdminLayout";
import { Card } from "@/components/Common";
import { useLobby } from "@/components/gaming/lobbyData";
import { api, errMsg } from "@/lib/api";

const MAX = 24;

function Row({ game, children, testId }) {
  return (
    <div className="flex items-center gap-3 px-4 py-2.5" data-testid={testId}>
      <img src={game.img} alt="" className="h-10 w-10 rounded object-cover bg-slate-100" />
      <div className="min-w-0 flex-1">
        <div className="truncate text-sm font-medium">{game.game_name}</div>
        <div className="text-xs text-slate-500">{game.provider}</div>
      </div>
      {children}
    </div>
  );
}

export default function FeaturedGames() {
  const lobby = useLobby();
  const [picked, setPicked] = useState(null);
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (picked === null && !lobby.loading) setPicked(lobby.featured); }, [lobby.loading, lobby.featured, picked]);
  const sel = picked || [];
  const byUid = useMemo(() => Object.fromEntries(lobby.games.map((g) => [g.game_uid, g])), [lobby.games]);
  const results = lobby.games.filter((g) => !sel.includes(g.game_uid) && (g.game_name + " " + g.provider).toLowerCase().includes(q.trim().toLowerCase())).slice(0, 40);
  const move = (i, d) => { const n = [...sel]; [n[i], n[i + d]] = [n[i + d], n[i]]; setPicked(n); };
  const save = async () => {
    setBusy(true);
    try {
      const { data } = await api.put("/admin/games/featured", { game_uids: sel });
      setPicked(data.game_uids);
      toast.success("Featured games saved");
    } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };

  return (
    <div>
      <PageHeader title="Featured Games" subtitle={`Games picked here appear first, in this order, in "Hot right now" on the home page. Up to ${MAX}.`}>
        <Button onClick={save} disabled={busy || picked === null} data-testid="featured-save-button">{busy ? "Saving…" : "Save"}</Button>
      </PageHeader>
      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <div className="border-b border-slate-200 px-4 py-3 text-sm font-semibold" data-testid="featured-count">Featured ({sel.length}/{MAX})</div>
          <div className="divide-y divide-slate-100" data-testid="featured-selected-list">
            {sel.length === 0 && <div className="px-4 py-10 text-center text-sm text-slate-500">No featured games yet. Add some from the list.</div>}
            {sel.map((uid, i) => (
              <Row key={uid} game={byUid[uid] || { game_name: "Unavailable game", provider: uid }} testId={`featured-item-${uid}`}>
                <Button size="icon" variant="ghost" disabled={i === 0} onClick={() => move(i, -1)} data-testid={`featured-up-${uid}`}><ArrowUp className="h-4 w-4" /></Button>
                <Button size="icon" variant="ghost" disabled={i === sel.length - 1} onClick={() => move(i, 1)} data-testid={`featured-down-${uid}`}><ArrowDown className="h-4 w-4" /></Button>
                <Button size="icon" variant="ghost" onClick={() => setPicked(sel.filter((u) => u !== uid))} data-testid={`featured-remove-${uid}`}><X className="h-4 w-4" /></Button>
              </Row>
            ))}
          </div>
        </Card>
        <Card>
          <div className="relative border-b border-slate-200 p-3">
            <Search className="absolute left-6 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
            <Input className="pl-9" placeholder="Search games or studio" value={q} onChange={(e) => setQ(e.target.value)} data-testid="featured-search" />
          </div>
          <div className="max-h-[560px] divide-y divide-slate-100 overflow-y-auto" data-testid="featured-results-list">
            {results.length === 0 && <div className="px-4 py-10 text-center text-sm text-slate-500">{lobby.loading ? "Loading games…" : lobby.games.length ? "No games match." : "No games available. Check the Game API in System Settings."}</div>}
            {results.map((g) => (
              <Row key={g.provider + g.game_uid} game={g} testId={`featured-result-${g.game_uid}`}>
                <Button size="sm" variant="outline" disabled={sel.length >= MAX} onClick={() => setPicked([...sel, g.game_uid])} data-testid={`featured-add-${g.game_uid}`}><Plus className="mr-1 h-3.5 w-3.5" />Add</Button>
              </Row>
            ))}
          </div>
        </Card>
      </div>
    </div>
  );
}
