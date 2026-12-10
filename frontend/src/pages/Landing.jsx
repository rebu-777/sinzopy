import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { ArrowRight, Flame, ShieldCheck, Sparkles, Trophy, Zap } from "lucide-react";
import { Banners } from "@/components/gaming/Banners";
import { GameCard } from "@/components/gaming/GameCard";
import { GamingFooter, GamingHeader } from "@/components/gaming/GamingHeader";
import { LobbyBrowser } from "@/components/gaming/LobbyBrowser";
import { Studios } from "@/components/gaming/Studios";
import { useLobby } from "@/components/gaming/lobbyData";
import "./landing.css";

const NAV = [["#featured", "Featured"], ["#lobby", "Lobby"], ["#studios", "Studios"], ["/games", "Games"]];

export default function Landing() {
  const lobby = useLobby();
  const nav = useNavigate();
  const [studio, setStudio] = useState("all");
  const toLogin = () => nav("/login", { state: { from: "/play" } });
  const pickStudio = (code) => { setStudio(code); document.getElementById("lobby")?.scrollIntoView({ behavior: "smooth" }); };
  const STATS = [[Flame, lobby.games.length ? `${lobby.games.length}+` : "—", "Games"], [Trophy, String(lobby.providers.length || "—"), "Game studios"], [Zap, "24/7", "Always open"], [ShieldCheck, "Verified", "Approved accounts"]];

  return (
    <div className="lp lp-noise" data-testid="landing-page">
      <div className="lp-glow h-[420px] w-[420px] bg-[#c8ff2e]/15 -top-40 -left-32" />
      <div className="lp-glow h-[380px] w-[380px] bg-[#ff3d6e]/15 top-[520px] right-[-140px]" />
      <GamingHeader nav={NAV}>
        <Link to="/signup" className="lp-btn lp-btn-ghost !h-11 !px-5 !hidden sm:!inline-flex" data-testid="landing-signup-button">Sign up</Link>
        <Link to="/login" className="lp-btn !h-11 !px-6" data-testid="landing-login-button">Login</Link>
      </GamingHeader>

      <section className="relative z-10 mx-auto max-w-[1320px] px-5 pt-8">
        <Banners cta="Play now" onCta={toLogin} ghost={<Link to="/games" className="lp-btn lp-btn-ghost" data-testid="landing-explore-button">Browse games</Link>} />
        <div className="mt-6 grid grid-cols-2 gap-4 lg:grid-cols-4">
          {STATS.map(([Icon, n, t], i) => (
            <div key={t} className="lp-card flex items-center gap-4 p-4" data-testid={`stat-${i}`}>
              <Icon className="h-6 w-6 shrink-0 text-[var(--lime)]" />
              <div><div className="lp-display text-xl leading-none">{n}</div><div className="mt-1 text-[11px] uppercase tracking-widest text-[var(--mute)]">{t}</div></div>
            </div>
          ))}
        </div>
      </section>

      <section id="featured" className={`gm-feature z-10 mt-16 ${lobby.featuredGames.length ? "" : "hidden"}`} data-testid="featured-section">
        <div className="mx-auto max-w-[1320px] px-5 py-14">
          <div className="mb-8 flex flex-wrap items-end justify-between gap-4">
            <div><div className="lp-eyebrow">Hand-picked</div><h2 className="lp-display mt-3 text-3xl sm:text-4xl">Featured <span className="text-[var(--lime)]">games</span></h2></div>
            <p className="max-w-xs text-sm text-[var(--mute)]">The games everyone is playing this week. Tap any one to start.</p>
          </div>
          <div className="gm-feature-grid" data-testid="featured-grid">
            {lobby.featuredGames.slice(0, 15).map((g, i) => <GameCard key={g.game_uid} game={g} onPlay={toLogin} index={i} rank={i + 1} big={i === 0} />)}
          </div>
        </div>
      </section>

      <section id="studios" className={`relative z-10 mx-auto max-w-[1320px] px-5 pt-16 ${lobby.providers.length ? "" : "hidden"}`}>
        <div className="lp-eyebrow">Game studios</div>
        <h2 className="lp-display mb-8 mt-3 text-3xl sm:text-4xl">Pick a studio</h2>
        <Studios providers={lobby.providers} active={studio} onPick={pickStudio} />
      </section>

      <section id="lobby" className="relative z-10 mx-auto max-w-[1320px] px-5 pb-20 pt-16">
        <div className="mb-8 flex flex-wrap items-end justify-between gap-4">
          <div><div className="lp-eyebrow">Game lobby</div><h2 className="lp-display mt-3 text-3xl sm:text-4xl">All games</h2></div>
          <Link to="/games" className="lp-nav-link inline-flex items-center gap-2" data-testid="landing-all-games">See all games <ArrowRight className="h-4 w-4" /></Link>
        </div>
        <LobbyBrowser lobby={lobby} onPlay={toLogin} studio={studio} onStudio={setStudio} max={24} />
      </section>

      <section id="why" className="relative z-10 border-y border-[var(--line)] bg-[var(--panel)]">
        <div className="mx-auto grid max-w-[1320px] gap-6 px-5 py-20 md:grid-cols-3">
          {[[Sparkles, "Top studios", "Games from leading studios, kept up to date automatically."],
            [ShieldCheck, "Private access", "Every new account is reviewed and approved by our team."],
            [Zap, "Quick start", "Pick a game and press play."]].map(([Icon, t, d], i) => (
            <div key={t} className="lp-card lp-cut p-7" data-testid={`why-${i}`}>
              <Icon className="h-7 w-7 text-[var(--lime)]" />
              <h3 className="lp-display mt-6 text-lg">{t}</h3>
              <p className="mt-2 text-sm leading-relaxed text-[var(--mute)]">{d}</p>
            </div>
          ))}
        </div>
      </section>

      <section className="relative z-10 mx-auto max-w-[1320px] px-5 py-20">
        <div className="lp-cut relative overflow-hidden bg-[var(--lime)] px-8 py-14 text-black md:px-14">
          <div className="lp-display pointer-events-none absolute -right-6 -top-10 text-[170px] leading-none text-black/10">GG</div>
          <h2 className="lp-display relative max-w-xl text-3xl sm:text-4xl">Ready to play?</h2>
          <p className="relative mt-3 max-w-md text-black/70">Pick a game and jump straight into the lobby.</p>
          <button onClick={toLogin} className="lp-btn relative mt-7 !bg-black !text-white hover:!bg-[#1a1d25]" data-testid="landing-cta-login">Play now <ArrowRight className="h-4 w-4" /></button>
        </div>
      </section>
      <GamingFooter />
    </div>
  );
}
