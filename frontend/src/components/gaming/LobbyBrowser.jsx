import { useEffect, useMemo, useState } from "react";
import { LayoutGrid, Search } from "lucide-react";
import { GameCard } from "./GameCard";
import { slug, typeIcon, typeLabel } from "./lobbyData";

const PAGE = 36;

export function LobbyBrowser({ lobby, onPlay, studio, onStudio, max, featured }) {
  const [cat, setCat] = useState("all");
  const [q, setQ] = useState("");
  const [shown, setShown] = useState(PAGE);
  const byCode = useMemo(() => Object.fromEntries(lobby.providers.map((p) => [p.code, p])), [lobby.providers]);
  const rank = useMemo(() => Object.fromEntries((featured || []).map((u, i) => [u, i])), [featured]);
  const ordered = useMemo(() => (featured?.length ? [...lobby.games].sort((a, b) => (rank[a.game_uid] ?? 999) - (rank[b.game_uid] ?? 999)) : lobby.games), [lobby.games, rank, featured]);
  const list = ordered.filter((g) => (cat === "all" || g.game_type === cat) && (studio === "all" || g.provider === studio)
    && g.game_name.toLowerCase().includes(q.trim().toLowerCase()));
  const limit = max || shown;
  useEffect(() => { setShown(PAGE); }, [cat, q, studio]);

  return (
    <div data-testid="lobby-browser">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="lb-scroll flex-1" data-testid="lobby-categories">
          <button onClick={() => setCat("all")} className={`lb-chip gm-chip ${cat === "all" ? "on" : ""}`} data-testid="category-all"><LayoutGrid className="h-4 w-4" />All</button>
          {lobby.types.map((t) => {
            const Icon = typeIcon(t);
            return <button key={t} onClick={() => setCat(t)} className={`lb-chip gm-chip ${cat === t ? "on" : ""}`} data-testid={`category-${slug(t)}`}><Icon className="h-4 w-4" />{typeLabel(t)}</button>;
          })}
        </div>
        <label className="lb-search">
          <Search className="h-4 w-4 text-[var(--mute)]" />
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search games" data-testid="lobby-search" />
        </label>
      </div>
      <div className="lb-scroll mt-3" data-testid="lobby-providers">
        <button onClick={() => onStudio("all")} className={`lb-chip lb-chip-sm ${studio === "all" ? "on" : ""}`} data-testid="provider-all">All studios</button>
        {lobby.providers.map((p) => (
          <button key={p.code} onClick={() => onStudio(p.code)} className={`lb-chip lb-chip-sm ${studio === p.code ? "on" : ""}`} data-testid={`provider-${slug(p.code)}`}>{p.name}</button>
        ))}
      </div>
      <LobbyGrid lobby={lobby} list={list} limit={limit} byCode={byCode} onPlay={onPlay} />
      {!max && list.length > limit && (
        <div className="mt-10 text-center"><button className="lp-btn lp-btn-ghost" onClick={() => setShown(shown + PAGE)} data-testid="lobby-show-more">Show more games</button></div>
      )}
    </div>
  );
}

function LobbyGrid({ lobby, list, limit, byCode, onPlay }) {
  if (lobby.loading) return <div className="lp-card mt-8 p-12 text-center text-sm text-[var(--mute)]" data-testid="game-loading">Loading games…</div>;
  if (!lobby.games.length) return <div className="lp-card mt-8 p-12 text-center text-sm text-[var(--mute)]" data-testid="game-empty">Games are coming soon. Check back shortly.</div>;
  if (!list.length) return <div className="lp-card mt-8 p-12 text-center text-sm text-[var(--mute)]" data-testid="game-no-match">No games match your filters.</div>;
  return (
    <div className="mt-8 grid grid-cols-2 gap-x-4 gap-y-7 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-6" data-testid="game-grid">
      {list.slice(0, limit).map((g, i) => <GameCard key={g.provider + g.game_uid} game={g} studio={byCode[g.provider]} onPlay={onPlay} index={i % 36} />)}
    </div>
  );
}
