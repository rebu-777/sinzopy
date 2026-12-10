import { useState } from "react";
import { Link } from "react-router-dom";
import { GamingFooter, GamingHeader } from "@/components/gaming/GamingHeader";
import { GamePlayer } from "@/components/gaming/GamePlayer";
import { LobbyBrowser } from "@/components/gaming/LobbyBrowser";
import { useLobby } from "@/components/gaming/lobbyData";
import { usePlay } from "@/components/gaming/usePlay";
import { useAuth } from "@/context/AuthContext";
import { homeFor } from "@/lib/home";
import "./landing.css";

export default function Games() {
  const lobby = useLobby();
  const { user } = useAuth();
  const { play, session, close } = usePlay();
  const [studio, setStudio] = useState("all");

  return (
    <div className="lp lp-noise" data-testid="games-page">
      <div className="lp-glow h-[420px] w-[420px] bg-[#c8ff2e]/12 -top-40 -left-32" />
      <GamingHeader nav={[["/", "Home"], ["/games", "Games"]]}>
        {user ? <Link to={homeFor(user.role)} className="lp-btn !h-11 !px-6" data-testid="games-account-button">My account</Link> : (
          <>
            <Link to="/signup" className="lp-btn lp-btn-ghost !h-11 !px-5 !hidden sm:!inline-flex" data-testid="games-signup-button">Sign up</Link>
            <Link to="/login" className="lp-btn !h-11 !px-6" data-testid="games-login-button">Login</Link>
          </>
        )}
      </GamingHeader>
      <section className="relative z-10 mx-auto max-w-[1320px] px-5 pb-20 pt-12">
        <div className="lp-eyebrow">Game selection</div>
        <h1 className="lp-display mb-3 mt-3 text-4xl sm:text-5xl" data-testid="games-title">All games</h1>
        <p className="mb-10 text-sm text-[var(--mute)]" data-testid="games-count">{lobby.games.length} games from {lobby.providers.length} studios. Press play to start.</p>
        <LobbyBrowser lobby={lobby} onPlay={play} studio={studio} onStudio={setStudio} />
      </section>
      <GamingFooter />
      <GamePlayer session={session} onClose={close} />
    </div>
  );
}
