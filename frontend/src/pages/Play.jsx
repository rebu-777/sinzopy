import { useEffect, useState } from "react";
import { LogOut, Wallet } from "lucide-react";
import { api } from "@/lib/api";
import { Banners } from "@/components/gaming/Banners";
import { GamingFooter, GamingHeader } from "@/components/gaming/GamingHeader";
import { GamePlayer } from "@/components/gaming/GamePlayer";
import { LobbyBrowser } from "@/components/gaming/LobbyBrowser";
import { Studios } from "@/components/gaming/Studios";
import { useLobby } from "@/components/gaming/lobbyData";
import { usePlay } from "@/components/gaming/usePlay";
import { useAuth } from "@/context/AuthContext";
import "./landing.css";

export default function Play() {
  const lobby = useLobby();
  const { user, logout } = useAuth();
  const { play, session, close } = usePlay();
  const [studio, setStudio] = useState("all");
  const [balance, setBalance] = useState(null);
  useEffect(() => {
    const load = () => api.get("/games/balance").then((r) => setBalance(r.data.balance)).catch(() => {});
    load();
    const t = setInterval(load, session ? 5000 : 30000);
    return () => clearInterval(t);
  }, [session]);
  const toLobby = () => document.getElementById("lobby")?.scrollIntoView({ behavior: "smooth" });

  return (
    <div className="lp lp-noise" data-testid="play-console">
      <div className="lp-glow h-[420px] w-[420px] bg-[#c8ff2e]/15 -top-40 -left-32" />
      <GamingHeader nav={[["#studios", "Studios"], ["#lobby", "Lobby"]]}>
        {balance !== null && <span className="flex items-center gap-2 rounded-full border border-[var(--line)] px-4 py-2 text-sm font-semibold text-[var(--lime)]" data-testid="play-balance"><Wallet className="h-4 w-4" />₹{balance}</span>}
        <span className="hidden items-center gap-2 text-xs uppercase tracking-widest text-[var(--mute)] sm:flex" data-testid="play-username">
          {user?.username}
        </span>
        <button onClick={logout} className="lp-btn lp-btn-ghost !h-11 !px-5" data-testid="play-logout-button"><LogOut className="h-4 w-4" />Logout</button>
      </GamingHeader>
      <section className="relative z-10 mx-auto max-w-[1320px] px-5 pt-8">
        <Banners cta="Browse games" onCta={toLobby} />
      </section>
      <section id="studios" className={`relative z-10 mx-auto max-w-[1320px] px-5 pt-14 ${lobby.providers.length ? "" : "hidden"}`}>
        <div className="lp-eyebrow">Game studios</div>
        <h2 className="lp-display mb-8 mt-3 text-3xl sm:text-4xl">Pick a studio</h2>
        <Studios providers={lobby.providers} active={studio} onPick={(c) => { setStudio(c); toLobby(); }} />
      </section>
      <section id="lobby" className="relative z-10 mx-auto max-w-[1320px] px-5 pb-20 pt-14">
        <div className="lp-eyebrow">Game lobby</div>
        <h2 className="lp-display mb-8 mt-3 text-3xl sm:text-4xl">Choose a game</h2>
        <LobbyBrowser lobby={lobby} onPlay={play} studio={studio} onStudio={setStudio} />
      </section>
      <GamingFooter />
      <GamePlayer session={session} onClose={close} />
    </div>
  );
}
