import { useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { ArrowRight, ChevronRight, Play, Search, ShieldCheck, Sparkles, Zap } from "lucide-react";
import { GameCard } from "@/components/gaming/GameCard";
import { Mark } from "@/components/gaming/GamingHeader";
import { LobbyBrowser } from "@/components/gaming/LobbyBrowser";
import { Studios } from "@/components/gaming/Studios";
import { typeLabel, useLobby } from "@/components/gaming/lobbyData";
import "./landing.css";

const NAV = [["#lobby", "Lobby"], ["#studios", "Studios"], ["#how", "How it works"], ["/games", "Games"]];
const FOOTER = [
  ["Explore", [["#lobby", "Lobby"], ["#studios", "Studios"], ["/games", "All games"]]],
  ["Learn", [["#how", "How it works"], ["#featured", "Featured"]]],
  ["Account", [["/signup", "Sign up"], ["/login", "Login"]]],
];

/** Map `value` from [inA, inB] → [outA, outB], clamped. */
function mapRange(value, inA, inB, outA, outB) {
  const t = Math.max(0, Math.min(1, (value - inA) / (inB - inA || 1)));
  return outA + t * (outB - outA);
}

/**
 * Continuous damped scroll-progress: a shadow scroll value is lerped toward the
 * real scroll and drives transform-only updates. Native scroll is never touched
 * (no preventDefault, no overflow lock) - only the read is smoothed.
 * The rAF loop stops once the value settles and restarts on the next scroll/resize,
 * so an idle page costs nothing; reduced motion tracks instantly instead of damping.
 */
function useDampedScroll(apply) {
  const applyRef = useRef(apply);
  applyRef.current = apply;
  useEffect(() => {
    const motionOK = !window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const lerp = motionOK ? 0.12 : 1;
    let smoothed = window.scrollY;
    let target = window.scrollY;
    let raf = 0;
    let running = false;
    const tick = () => {
      smoothed += (target - smoothed) * lerp;
      if (Math.abs(target - smoothed) < 0.1) { smoothed = target; running = false; }
      applyRef.current(smoothed);
      raf = running ? requestAnimationFrame(tick) : 0;
    };
    const kick = () => {
      target = window.scrollY;
      if (!running) { running = true; raf = requestAnimationFrame(tick); }
    };
    window.addEventListener("scroll", kick, { passive: true });
    window.addEventListener("resize", kick, { passive: true });
    kick();
    applyRef.current(smoothed);
    return () => {
      window.removeEventListener("scroll", kick);
      window.removeEventListener("resize", kick);
      cancelAnimationFrame(raf);
    };
  }, []);
}

/** Add `is-in` once the element scrolls into view; `once` keeps it afterwards. */
function useReveal(once = true) {
  const ref = useRef(null);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    if (typeof IntersectionObserver === "undefined") { el.classList.add("is-in"); return; }
    const io = new IntersectionObserver(([e]) => {
      if (e.isIntersecting) { el.classList.add("is-in"); if (once) io.disconnect(); }
      else if (!once) el.classList.remove("is-in");
    }, { threshold: 0.12, rootMargin: "0px 0px -8% 0px" });
    io.observe(el);
    return () => io.disconnect();
  }, [once]);
  return ref;
}

function LpNav({ progressRef }) {
  const [solid, setSolid] = useState(false);
  useEffect(() => {
    const onScroll = () => setSolid(window.scrollY > 24);
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);
  return (
    <header className={`lp-nav ${solid ? "is-solid" : ""}`}>
      <div className="lp-nav-progress" ref={progressRef} aria-hidden="true" />
      <div className="mx-auto flex h-14 max-w-[1120px] items-center justify-between gap-6 px-5">
        <Mark />
        <nav className="hidden items-center gap-8 md:flex">
          {NAV.map(([href, label]) => (href.startsWith("#")
            ? <a key={href} href={href} className="lp-nav-link">{label}</a>
            : <Link key={href} to={href} className="lp-nav-link">{label}</Link>))}
        </nav>
        <div className="flex items-center gap-4">
          <Link to="/signup" className="lp-quiet-link hidden sm:inline" data-testid="landing-signup-button">Sign up</Link>
          <Link to="/login" className="lp-pill" data-testid="landing-login-button">Login</Link>
        </div>
      </div>
    </header>
  );
}

/** The real lobby UI, faithfully rebuilt (real text and controls, not an abstract placeholder). */
function ProductMock({ games = [], counts = {} }) {
  const chips = Object.entries(counts).slice(0, 4);
  return (
    <div className="lp-mock" role="img" aria-label="The Moongames lobby interface">
      <div className="lp-mock-bar">
        <span className="lp-mock-dot" /><span className="lp-mock-dot" /><span className="lp-mock-dot" />
        <span className="lp-mock-url">moongames / lobby</span>
      </div>
      <div className="lp-mock-body">
        <aside className="lp-mock-side">
          <Mark />
          <div className="lp-mock-search"><Search className="h-4 w-4" /><span>Search games</span></div>
          {["Lobby", "Slots", "Live Casino", "Crash", "Fishing"].map((t, i) => (
            <span key={t} className={`lp-mock-row ${i === 0 ? "on" : ""}`}>{t}</span>
          ))}
        </aside>
        <div className="lp-mock-main">
          <div className="lp-mock-hero">
            <span className="lp-mock-eyebrow">Featured</span>
            <div className="lp-mock-title">Tonight&apos;s picks</div>
            <span className="lp-mock-cta">Play now <ArrowRight className="h-3 w-3" /></span>
          </div>
          <div className="lp-mock-chips">{chips.map(([t, n]) => <span key={t} className="lp-mock-chip">{typeLabel(t)} <b>{n}</b></span>)}</div>
          <div className="lp-mock-grid">
            {games.slice(0, 6).map((g) => (
              <div key={g.game_uid} className="lp-mock-card">
                <img src={g.img} alt="" loading="lazy" />
                <span>{g.game_name}</span>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}

/** A single game as the hero product: real cover, real title, real type. */
function ProductCard({ game, onPlay }) {
  return (
    <div className="mx-auto max-w-[560px]">
      <div className="lp-product">
        <div className="lp-product-media">
          {game?.img
            ? <img src={game.img} alt={game.game_name} className="lp-product-img" />
            : <div className="lp-product-img lp-product-empty"><Play className="h-10 w-10" /></div>}
        </div>
        <div className="lp-product-meta">
          <div className="min-w-0 flex-1 text-left">
            <div className="truncate text-[17px] font-semibold" data-testid="hero-game-name">{game?.game_name || "The lobby"}</div>
            <div className="mt-0.5 text-[12px] uppercase tracking-[0.14em] text-[var(--lp-ink-2)]">{game ? typeLabel(game.game_type) : "Ready when you are"}</div>
          </div>
          <button onClick={onPlay} className="lp-pill lp-pill-sm">Play <Play className="h-3.5 w-3.5" fill="currentColor" /></button>
        </div>
      </div>
    </div>
  );
}

export default function Landing() {
  const lobby = useLobby();
  const nav = useNavigate();
  const [studio, setStudio] = useState("all");
  const [wide, setWide] = useState(() => window.matchMedia("(min-width: 1024px)").matches);
  const pinnedRef = useRef(null);
  const pinnedInner = useRef(null);
  const heroRef = useRef(null);
  const progressRef = useRef(null);
  const pinGeom = useRef({ start: 0, end: 1 }); // measured off the scroll path, never in a frame
  const docGeom = useRef(1);
  const mockRef = useReveal();
  const whyRef = useReveal();
  const ctaRef = useReveal();
  const studiosRef = useReveal();
  const toLogin = () => nav("/login", { state: { from: "/play" } });
  const pickStudio = (code) => { setStudio(code); document.getElementById("lobby")?.scrollIntoView({ behavior: "smooth" }); };

  useEffect(() => {
    const mq = window.matchMedia("(min-width: 1024px)");
    const on = () => setWide(mq.matches);
    mq.addEventListener("change", on);
    return () => mq.removeEventListener("change", on);
  }, []);

  // Page geometry for the progress hairline; re-measured when content height changes.
  useEffect(() => {
    const measure = () => { docGeom.current = Math.max(1, document.documentElement.scrollHeight - window.innerHeight); };
    measure();
    const ro = typeof ResizeObserver !== "undefined" ? new ResizeObserver(measure) : null;
    ro?.observe(document.documentElement);
    window.addEventListener("resize", measure);
    return () => { ro?.disconnect(); window.removeEventListener("resize", measure); };
  }, []);

  // Pinned-scene geometry: cached here so the scroll frame only writes transforms.
  useEffect(() => {
    const el = pinnedRef.current;
    if (!el) return;
    const measure = () => {
      const start = el.offsetTop;
      pinGeom.current = { start, end: start + el.offsetHeight - window.innerHeight };
    };
    measure();
    const ro = typeof ResizeObserver !== "undefined" ? new ResizeObserver(measure) : null;
    ro?.observe(el);
    window.addEventListener("resize", measure);
    return () => { ro?.disconnect(); window.removeEventListener("resize", measure); };
  }, [lobby.featuredGames.length]);

  useDampedScroll((y) => {
    if (heroRef.current) {
      heroRef.current.style.transform = `translateY(${mapRange(y, 0, 600, 0, -48).toFixed(2)}px)`;
      heroRef.current.style.opacity = mapRange(y, 0, 600, 1, 0.4).toFixed(3);
    }
    if (progressRef.current) {
      progressRef.current.style.transform = `scaleX(${Math.min(1, y / docGeom.current).toFixed(4)})`;
    }
    if (pinnedInner.current) {
      const { start, end } = pinGeom.current;
      const p = Math.max(0, Math.min(1, (y - start) / (end - start || 1)));
      pinnedInner.current.style.transform = `translateY(${mapRange(p, 0, 1, 32, 0).toFixed(2)}px) scale(${mapRange(p, 0, 1, 0.94, 1).toFixed(4)})`;
      pinnedInner.current.style.opacity = mapRange(p, 0, 0.3, 0.3, 1).toFixed(3);
    }
  });

  const heroGame = lobby.featuredGames[0] || lobby.games[0];

  return (
    <div className="lp lp-lp" data-testid="landing-page">
      <LpNav progressRef={progressRef} />

      {/* Hero: the product is the hero. One accent, type + space carry it. */}
      <section className="lp-hero mx-auto max-w-[1120px] px-5 text-center">
        <div className="lp-hero-aura" aria-hidden="true" />
        <div ref={heroRef} className="lp-will-change relative">
          <div className="lp-kicker"><span className="lp-kicker-dot" />The game lobby, rethought</div>
          <h1 className="lp-h1">
            The lobby,
            <br />
            <span className="lp-accent">without the noise.</span>
          </h1>
          <p className="lp-hero-sub lp-lede mx-auto mt-6 max-w-lg">
            Every game from the studios you know, in one calm place. Pick one and play.
          </p>
          <div className="mt-9 flex flex-wrap items-center justify-center gap-x-8 gap-y-4">
            <button onClick={toLogin} className="lp-cta" data-testid="landing-cta-login">
              Play now <ChevronRight className="h-4 w-4" />
            </button>
            <Link to="/games" className="lp-link-quiet" data-testid="landing-explore-button">Browse all games</Link>
          </div>
        </div>
        <div className="lp-hero-product mt-14" data-testid="hero-product">
          <ProductCard game={heroGame} onPlay={toLogin} />
        </div>
      </section>

      {/* One idea: the lobby is the product. */}
      <section className="lp-f5">
        <div className="mx-auto max-w-[1120px] px-5 py-28 text-center">
          <div className="lp-reveal" ref={mockRef}>
            <div className="lp-eyebrow">The lobby</div>
            <h2 className="lp-h2 mt-3">One place. Every game.</h2>
            <p className="lp-lede mx-auto mt-5 max-w-xl">Browse by studio, by type, or just scroll. One account works across the whole lobby.</p>
            <div className="lp-mock-wrap mt-14 text-left">
              <ProductMock games={lobby.games} counts={lobby.counts} />
            </div>
          </div>
        </div>
      </section>

      {/* One idea: featured, a pinned scene driven by continuous scroll progress. */}
      {lobby.featuredGames.length > 0 && (
        <section ref={pinnedRef} id="featured" className="lp-pin" data-testid="featured-section">
          <div className="lp-pin-sticky">
            <div className="mx-auto max-w-[1120px] px-5">
              <div className="lp-eyebrow">Hand-picked</div>
              <h2 className="lp-h2 mt-3">Featured this week</h2>
              <div ref={pinnedInner} className="lp-pin-inner lp-will-change mt-10 grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-6" data-testid="featured-grid">
                {lobby.featuredGames.slice(0, wide ? 12 : 6).map((g, i) => <GameCard key={g.game_uid} game={g} onPlay={toLogin} index={i} rank={i + 1} />)}
              </div>
            </div>
          </div>
        </section>
      )}

      {/* One idea: three quiet facts, no cards. */}
      <section id="how" className="mx-auto max-w-[1120px] px-5 py-28">
        <div className="lp-reveal" ref={whyRef}>
          <div className="lp-eyebrow">Why Moongames</div>
          <h2 className="lp-h2 mt-3">Simple by design.</h2>
          <div className="mt-14 grid gap-x-12 gap-y-12 md:grid-cols-3">
            {[[Sparkles, "Top studios", "Games from leading studios, kept up to date automatically."],
              [ShieldCheck, "Reviewed accounts", "Every new account is checked by our team before it goes live."],
              [Zap, "Quick start", "Pick a game and press play. No setup, no clutter."]].map(([Icon, t, d], i) => (
              <div key={t} className="lp-why" style={{ transitionDelay: `${i * 90}ms` }} data-testid={`why-${i}`}>
                <span className="lp-why-icon"><Icon className="h-6 w-6" strokeWidth={1.75} /></span>
                <h3 className="lp-h3 mt-5">{t}</h3>
                <p className="lp-small mt-2">{d}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* The one purposeful dark moment. */}
      <section className="lp-dark">
        <div className="lp-dark-glow" aria-hidden="true" />
        <div className="lp-reveal relative mx-auto max-w-[1120px] px-5 py-32 text-center" ref={ctaRef}>
          <h2 className="lp-h2">Ready to play?</h2>
          <p className="lp-lede mx-auto mt-5 max-w-md">Pick a game and jump straight into the lobby.</p>
          <button onClick={toLogin} className="lp-pill lp-pill-light mt-9" data-testid="landing-play-again">Play now <ArrowRight className="h-4 w-4" /></button>
        </div>
      </section>

      {lobby.providers.length > 0 && (
        <section id="studios" className="mx-auto max-w-[1120px] px-5 py-28">
          <div className="lp-reveal" ref={studiosRef}>
            <div className="lp-eyebrow">Game studios</div>
            <h2 className="lp-h2 mb-10 mt-3">Pick a studio</h2>
            <Studios providers={lobby.providers} active={studio} onPick={pickStudio} />
          </div>
        </section>
      )}

      <section id="lobby" className="mx-auto max-w-[1120px] px-5 pb-28">
        <div className="mb-8 flex flex-wrap items-end justify-between gap-4">
          <div><div className="lp-eyebrow">All games</div><h2 className="lp-h2 mt-3">The full lobby</h2></div>
          <Link to="/games" className="lp-link-quiet inline-flex items-center gap-1" data-testid="landing-all-games">See all games <ChevronRight className="h-4 w-4" /></Link>
        </div>
        <LobbyBrowser lobby={lobby} onPlay={toLogin} studio={studio} onStudio={setStudio} max={24} />
      </section>

      <footer className="lp-footer">
        <div className="mx-auto max-w-[1120px] px-5">
          <div className="grid gap-10 border-b border-[var(--lp-line)] pb-10 sm:grid-cols-2 md:grid-cols-[1.6fr_repeat(3,1fr)]">
            <div>
              <Mark />
              <p className="mt-4 max-w-[30ch] text-[12px] leading-relaxed text-[var(--lp-ink-2)]">
                A calm lobby for every game from the studios you know.
              </p>
            </div>
            {FOOTER.map(([title, links]) => (
              <div key={title}>
                <div className="text-[12px] font-semibold">{title}</div>
                <ul className="mt-3 space-y-2 text-[12px] text-[var(--lp-ink-2)]">
                  {links.map(([href, label]) => (
                    <li key={href}>
                      {href.startsWith("#")
                        ? <a href={href} className="transition-colors hover:text-[var(--lp-ink)]">{label}</a>
                        : <Link to={href} className="transition-colors hover:text-[var(--lp-ink)]">{label}</Link>}
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </div>
          <p className="pt-8 text-[12px] text-[var(--lp-ink-2)]" data-testid="landing-footer-note">
            18+ only. Play responsibly. © {new Date().getFullYear()} Moongames
          </p>
        </div>
      </footer>
    </div>
  );
}
