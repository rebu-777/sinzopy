import { useEffect, useMemo, useState } from "react";
import { Cherry, Club, Dices, Fish, Gamepad2, Grid3x3, LayoutGrid, Rocket, Spade, Trophy, Users, Video } from "lucide-react";
import { api } from "@/lib/api";
import iconUids from "./gameIcons.json";

const ICONS = new Set(iconUids);

const TYPE_LABEL = { slot: "Slots", "casino live": "Live Casino", table: "Table", fish: "Fishing", card: "Cards", arcade: "Arcade", "hundred-player": "Multiplayer", bingo: "Bingo", crash: "Crash", sports: "Sports", lobby: "Lobbies" };
const TYPE_ICON = { slot: Cherry, "casino live": Video, table: Spade, fish: Fish, card: Club, arcade: Gamepad2, "hundred-player": Users, bingo: Grid3x3, crash: Rocket, sports: Trophy, lobby: LayoutGrid };

export const typeLabel = (t) => TYPE_LABEL[t] || t.charAt(0).toUpperCase() + t.slice(1);
export const typeIcon = (t) => TYPE_ICON[t] || Dices;
export const slug = (s) => String(s).toLowerCase().replace(/[^a-z0-9]+/g, "-");

export function useLobby() {
  const [live, setLive] = useState(null);
  const [featured, setFeatured] = useState(null);
  useEffect(() => {
    api.get("/lobby").then((r) => setLive(r.data)).catch(() => setLive({ configured: false, providers: [], games: [] }));
    api.get("/games/featured").then((r) => setFeatured(r.data.game_uids || [])).catch(() => setFeatured([]));
  }, []);
  return useMemo(() => {
    const games = (live?.games || []).filter((g) => g.image || ICONS.has(g.game_uid)).map((g) => ({ ...g, real: true, img: g.image || `/games/${g.game_uid}.webp` }));
    const counts = games.reduce((m, g) => ({ ...m, [g.game_type]: (m[g.game_type] || 0) + 1 }), {});
    const types = Object.keys(counts).sort((a, b) => counts[b] - counts[a]);
    const providers = (live?.providers || []).map((p) => ({ ...p, count: games.filter((g) => g.provider === p.code).length })).filter((p) => p.count);
    const byUid = Object.fromEntries(games.map((g) => [g.game_uid, g]));
    const featuredGames = (featured || []).map((u) => byUid[u]).filter(Boolean);
    return { loading: live === null || featured === null, games, providers, types, counts, featured: featured || [], featuredGames };
  }, [live, featured]);
}
