import { ExternalLink, X } from "lucide-react";

export function GamePlayer({ session, onClose }) {
  if (!session) return null;
  return (
    <div className="gm-player" data-testid="game-player">
      <div className="flex items-center justify-between gap-4 border-b border-[var(--line)] px-4 py-3">
        <div className="min-w-0">
          <div className="truncate lp-display text-sm" data-testid="game-player-title">{session.game.game_name}</div>
        </div>
        <div className="flex items-center gap-2">
          <a href={session.url} target="_blank" rel="noopener noreferrer" className="lp-btn lp-btn-ghost !h-10 !px-4 !text-xs" data-testid="game-player-newtab"><ExternalLink className="h-4 w-4" />New tab</a>
          <button onClick={onClose} className="lp-btn !h-10 !px-4 !text-xs" data-testid="game-player-close"><X className="h-4 w-4" />Close</button>
        </div>
      </div>
      <iframe src={session.url} title={session.game.game_name} className="h-full w-full flex-1 border-0 bg-black" allow="autoplay; fullscreen" allowFullScreen data-testid="game-player-frame" />
    </div>
  );
}
