import { slug } from "./lobbyData";

export function Studios({ providers, active, onPick }) {
  if (!providers.length) return null;
  return (
    <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6" data-testid="studio-grid">
      {providers.map((p, i) => (
        <button key={p.code} onClick={() => onPick(p.code)} className={`gm-studio lp-cut ${active === p.code ? "on" : ""}`}
          style={{ animationDelay: `${i * 40}ms` }} data-testid={`studio-card-${slug(p.code)}`}>
          <span className="lp-display text-lg leading-tight">{p.name}</span>
          <span className="mt-1 text-[11px] uppercase tracking-widest text-[var(--mute)]">{p.count} games</span>
        </button>
      ))}
    </div>
  );
}
