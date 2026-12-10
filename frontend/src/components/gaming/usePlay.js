import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { api, errMsg } from "@/lib/api";
import { useAuth } from "@/context/AuthContext";

export function usePlay() {
  const { user } = useAuth();
  const nav = useNavigate();
  const [session, setSession] = useState(null);
  const [busy, setBusy] = useState(false);

  const play = async (game) => {
    if (!user) return nav("/login", { state: { from: "/play" } });
    if (user.role !== "demo") return toast.info("Games are not available on this account.");
    if (busy) return;
    setBusy(true);
    const t = toast.loading(`Opening ${game.game_name}…`);
    try {
      const { data } = await api.post("/games/launch", { game_uid: game.game_uid, platform: window.innerWidth < 768 ? 2 : 1 });
      setSession({ game, url: data.url });
      toast.dismiss(t);
    } catch (e) {
      toast.error(errMsg(e), { id: t });
    } finally {
      setBusy(false);
    }
  };
  return { play, session, close: () => setSession(null) };
}
