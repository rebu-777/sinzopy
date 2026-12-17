import { Link } from "react-router-dom";
import { Fingerprint, Lock, ShieldCheck } from "lucide-react";
import { MoonMark } from "./MoonMark";
import "../pages/landing.css";

const TRUST = [
  [Lock, "Encrypted sessions", "Credentials and tokens never sit in browser storage."],
  [ShieldCheck, "Approved accounts only", "Every new account is reviewed by our team before it can play."],
  [Fingerprint, "Two-factor ready", "Authenticator codes are supported on every account."],
];

export const AuthShell = ({ children }) => (
  <div className="lp lp-noise" data-testid="auth-shell">
    <div className="lp-grid" />
    <div className="lp-glow h-[440px] w-[440px] bg-[#7C3AED]/20 -left-40 -top-44" />
    <div className="lp-glow h-[380px] w-[380px] bg-[#F43F5E]/15 bottom-[-170px] right-[-130px]" />

    <div className="auth-wrap">
      <aside className="auth-side">
        <Link to="/" className="lp-display flex items-center gap-3 text-xl tracking-wider" data-testid="auth-brand">
          <span className="lp-cut grid h-10 w-10 place-items-center bg-[var(--lime)] text-white">
            <MoonMark className="h-6 w-6" />
          </span>
          Moongames
        </Link>
        <div className="hidden lg:block">
          <p className="lp-display mt-14 max-w-md text-4xl leading-[1.06] sm:text-5xl">
            Your games.<br />Your <span className="text-[var(--lime)]">balance</span>.<br />Locked down.
          </p>
          <ul className="mt-12 max-w-sm space-y-5">
            {TRUST.map(([Icon, title, body]) => (
              <li key={title} className="flex gap-3">
                <Icon className="mt-0.5 h-4 w-4 shrink-0 text-[var(--lime)]" />
                <div>
                  <div className="text-sm font-semibold text-white">{title}</div>
                  <div className="mt-0.5 text-xs leading-relaxed text-[var(--mute)]">{body}</div>
                </div>
              </li>
            ))}
          </ul>
        </div>
        <p className="hidden text-[11px] uppercase tracking-[0.24em] text-[var(--mute)] lg:block">18+ only · Play responsibly</p>
      </aside>

      <main className="auth-main">
        <div className="auth-card lp-cut lp-rise">{children}</div>
      </main>
    </div>
  </div>
);
