import { Link } from "react-router-dom";
import { MoonMark } from "@/components/MoonMark";

export function Mark() {
  return (
    <Link to="/" className="flex items-center gap-3" data-testid="landing-logo">
      <span className="lp-cut grid h-9 w-9 place-items-center bg-[var(--lime)] text-white">
        <MoonMark className="h-5 w-5" />
      </span>
      <span className="lp-display text-xl tracking-wider">Moongames</span>
    </Link>
  );
}

export function GamingHeader({ nav, children }) {
  return (
    <header className="sticky top-0 z-30 border-b border-[var(--line)] bg-[#0F0F23]/85 backdrop-blur-md">
      <div className="mx-auto flex max-w-[1320px] items-center justify-between gap-6 px-5 py-4">
        <Mark />
        <nav className="hidden items-center gap-9 lg:flex">
          {nav.map(([href, label]) => (
            href.startsWith("#") ? <a key={href} href={href} className="lp-nav-link" data-testid={`nav-${label.toLowerCase()}`}>{label}</a>
              : <Link key={href} to={href} className="lp-nav-link" data-testid={`nav-${label.toLowerCase()}`}>{label}</Link>
          ))}
        </nav>
        <div className="flex items-center gap-3">{children}</div>
      </div>
    </header>
  );
}

export function GamingFooter() {
  return (
    <footer className="relative z-10 border-t border-[var(--line)]">
      <div className="mx-auto flex max-w-[1320px] flex-col items-center justify-between gap-4 px-5 py-8 text-xs uppercase tracking-[0.18em] text-[var(--mute)] md:flex-row">
        <Mark />
        <span data-testid="landing-footer-note">18+ only. Play responsibly. © {new Date().getFullYear()} Moongames</span>
      </div>
    </footer>
  );
}
